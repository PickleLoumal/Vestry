import { env, exports } from "cloudflare:workers";
import { evictDurableObject, reset } from "cloudflare:test";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { digest, IDS, NAMES } from "../src/protocol.js";
const base = "https://prompts.example";
const a = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
  b = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
  device = "dddddddd-dddd-4ddd-8ddd-dddddddddddd";
let current, network;
const user = (id) => ({
  id,
  email: `${id[0]}@example.com`,
  user_metadata: { full_name: `User ${id[0]}` },
});
const admin = (path, body, token = "admin-test") =>
  exports.default.fetch(base + "/admin/api/" + path, {
    method: body ? "POST" : "GET",
    headers: { Authorization: `Bearer ${token}`, "X-Vestry-Admin": "1" },
    body: body ? JSON.stringify(body) : undefined,
  });
const receipt = (p, token = "user-a") =>
  exports.default.fetch(base + "/runtime/prompts/receipts", {
    method: "POST",
    headers: { Authorization: `Bearer ${token}` },
    body: JSON.stringify(p),
  });
beforeEach(() => {
  current = dict();
  network = vi.fn(async (input, init) => {
    const request = new Request(input, init),
      url = new URL(request.url);
    if (url.pathname === "/auth/v1/user") {
      const token = request.headers.get("Authorization");
      return token === "Bearer user-a"
        ? Response.json(user(a))
        : token === "Bearer user-b"
          ? Response.json(user(b))
          : Response.json({}, { status: 401 });
    }
    if (url.pathname === "/auth/v1/admin/users")
      return Response.json({ users: [user(a), user(b)] });
    if (url.pathname === "/api/public/v2/prompts")
      return Response.json({
        data: NAMES.map((name) => ({ name, versions: [1, 2] })),
      });
    const parts = url.pathname
        .replace("/api/public/v2/prompts/", "")
        .split("/"),
      name = parts[0];
    expect(NAMES).toContain(name);
    if (request.method === "PATCH") {
      current[name] = Number(parts[2]);
      return Response.json({});
    }
    return Response.json({
      name,
      version: Number(url.searchParams.get("version") ?? current[name]),
      type: "text",
      prompt: `Guidance ${name} ${url.searchParams.get("version") ?? current[name]}`,
      config: { vestry_contract: 1 },
      labels: ["production"],
    });
  });
  vi.stubGlobal("fetch", network);
});
function dict() {
  return Object.fromEntries(NAMES.map((n) => [n, 1]));
}
afterEach(async () => {
  await reset();
  vi.unstubAllGlobals();
});
async function payload() {
  const response = await exports.default.fetch(
    base + "/runtime/prompts?contract_version=1&label=production",
  );
  const bundle = await response.json();
  return {
    schema_version: 1,
    device_id: device,
    seq: 1,
    device_name: "Mac test",
    platform: "Darwin",
    app_version: "0.4.0",
    installed_revision: await digest(JSON.stringify(bundle)),
    installed: await Promise.all(
      bundle.prompts.map(async (p) => ({
        prompt_id: p.prompt_id,
        version: p.version,
        sha256: await digest(p.text),
      })),
    ),
    used: [],
    sync_error: null,
  };
}
it("requires authentication and isolates receipt ownership from client claims", async () => {
  expect((await admin("overview", null, "wrong")).status).toBe(401);
  const p = await payload();
  expect((await receipt(p, "wrong")).status).toBe(401);
  expect((await receipt({ ...p, user_id: b })).status).toBe(400);
  expect((await receipt(p)).status).toBe(200);
  const view = await (await admin("overview")).json();
  expect(view.summary).toMatchObject({
    users: 2,
    devices: 1,
    current: 1,
    unreported: 1,
  });
  expect(view.rows.find((r) => r.device_id === device).user_id).toBe(a);
  expect(view.rows.find((r) => r.user_id === b).sync_state).toBe("unreported");
});
it("retains newest receipt across reordering, duplicates and eviction", async () => {
  const p = await payload();
  await receipt(p);
  expect(
    (
      await receipt({
        ...p,
        installed: p.installed.map((x) => ({ ...x, sha256: "0".repeat(64) })),
        seq: 2,
      })
    ).status,
  ).toBe(409);
  const newest = { ...p, seq: 2, sync_error: "http_503" };
  await receipt(newest);
  expect((await (await receipt(p)).json()).accepted).toBe(false);
  expect((await (await receipt(newest)).json()).accepted).toBe(true);
  expect((await receipt({ ...newest, sync_error: null })).status).toBe(409);
  await evictDurableObject(
    env.PROMPTS.get(env.PROMPTS.idFromName("contract-1:production")),
  );
  const view = await (await admin("overview?state=failed")).json();
  expect(view.rows[0].seq).toBe(2);
  expect(view.total).toBe(1);
  const history = await (
    await admin(`history?user=${a}&device=${device}`)
  ).json();
  expect(history).toHaveLength(2);
});
it("reports actual usage independently and scopes the same device to its authenticated users", async () => {
  const p = await payload();
  await receipt({ ...p, used: [{ ...p.installed[0], at: Date.now() }] });
  await receipt(p, "user-b");
  const view = await (await admin("overview")).json();
  expect(view.summary.devices).toBe(2);
  expect(view.rows.find((r) => r.user_id === a).used).toHaveLength(1);
  expect(view.rows.find((r) => r.user_id === b).used).toHaveLength(0);
});
it("serializes publication with expected revision, confirms rollback and audits", async () => {
  const p = await payload();
  await receipt(p);
  expect(
    (
      await admin("publish", {
        name: "daily-v1",
        version: 2,
        expected_revision: "old",
      })
    ).status,
  ).toBe(409);
  expect(current["daily-v1"]).toBe(1);
  const response = await admin("publish", {
    name: "daily-v1",
    version: 2,
    expected_revision: p.installed_revision,
  });
  expect(response.status).toBe(200);
  const revision = (await response.json()).revision;
  const changed = await (await admin("overview")).json();
  expect(changed.summary.pending).toBe(1);
  expect(changed.rows[0].installed).toEqual(p.installed);
  expect(
    (
      await admin("publish", {
        name: "daily-v1",
        version: 1,
        expected_revision: revision,
      })
    ).status,
  ).toBe(200);
  expect((await (await admin("overview")).json()).summary.current).toBe(1);
  const audit = await (await admin("audit")).json();
  expect(audit.map((e) => e.outcome)).toEqual([
    "confirmed",
    "confirmed",
    "release_changed",
  ]);
});
it("issues secure admin cookies, requires CSRF headers and rejects cross-origin writes", async () => {
  const login = await exports.default.fetch(base + "/admin/api/login", {
    method: "POST",
    body: JSON.stringify({ token: "admin-test" }),
  });
  expect(login.status).toBe(200);
  const cookie = login.headers.get("set-cookie");
  expect(cookie).toContain("HttpOnly; Secure; SameSite=Strict");
  expect(
    (
      await exports.default.fetch(base + "/admin/api/overview", {
        headers: { Cookie: cookie.split(";")[0] },
      })
    ).status,
  ).toBe(200);
  expect(
    (
      await exports.default.fetch(base + "/admin/api/directory", {
        method: "POST",
        headers: { Cookie: cookie.split(";")[0] },
      })
    ).status,
  ).toBe(403);
  expect(
    (
      await exports.default.fetch(base + "/admin/api/login", {
        method: "POST",
        headers: { Origin: "https://evil.example" },
        body: JSON.stringify({ token: "admin-test" }),
      })
    ).status,
  ).toBe(403);
});
