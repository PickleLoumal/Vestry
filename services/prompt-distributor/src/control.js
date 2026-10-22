import { boundedJson, digest, IDS, NAMES, validatePrompt } from "./protocol.js";

const json = (body, status = 200) =>
  Response.json(body, { status, headers: { "Cache-Control": "no-store" } });
const encoder = new TextEncoder();
const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[1-5][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i;
const hex = /^[a-f0-9]{64}$/;
export class ControlError extends Error {
  constructor(status, code) {
    super(code);
    this.status = status;
  }
}
export function initializeControl(ctx) {
  const sql = ctx.storage.sql;
  sql.exec(
    `CREATE TABLE IF NOT EXISTS prompt_devices (user_id TEXT NOT NULL, device_id TEXT NOT NULL, seq INTEGER NOT NULL, payload_hash TEXT NOT NULL, payload TEXT NOT NULL, first_seen INTEGER NOT NULL, last_seen INTEGER NOT NULL, installed_at INTEGER NOT NULL, PRIMARY KEY(user_id,device_id))`,
  );
  sql.exec(
    `CREATE INDEX IF NOT EXISTS prompt_devices_seen ON prompt_devices(last_seen)`,
  );
  sql.exec(
    `CREATE TABLE IF NOT EXISTS prompt_users (id TEXT PRIMARY KEY, email TEXT, name TEXT, directory_at INTEGER NOT NULL)`,
  );
  sql.exec(
    `CREATE TABLE IF NOT EXISTS prompt_receipts (id INTEGER PRIMARY KEY, user_id TEXT NOT NULL, device_id TEXT NOT NULL, received_at INTEGER NOT NULL, seq INTEGER NOT NULL, payload TEXT NOT NULL)`,
  );
  sql.exec(
    `CREATE INDEX IF NOT EXISTS prompt_receipts_device ON prompt_receipts(user_id,device_id,id DESC)`,
  );
  sql.exec(
    `CREATE TABLE IF NOT EXISTS prompt_releases (revision TEXT PRIMARY KEY, published_at INTEGER NOT NULL, metadata TEXT NOT NULL)`,
  );
  sql.exec(
    `CREATE TABLE IF NOT EXISTS prompt_admin_audit (id INTEGER PRIMARY KEY, at INTEGER NOT NULL, operation TEXT NOT NULL, detail TEXT NOT NULL, outcome TEXT NOT NULL)`,
  );
}
export async function rememberRelease(ctx, record) {
  const metadata = await Promise.all(
    record.bundle.prompts.map(async (p) => ({
      prompt_id: p.prompt_id,
      version: p.version,
      sha256: await digest(p.text),
    })),
  );
  ctx.storage.sql.exec(
    "INSERT OR IGNORE INTO prompt_releases VALUES (?,?,?)",
    record.revision,
    Date.now(),
    JSON.stringify(metadata),
  );
}
function exactKeys(value, keys) {
  return (
    value &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Object.keys(value).every((k) => keys.includes(k))
  );
}
export function validateReceipt(p) {
  if (
    !exactKeys(p, [
      "schema_version",
      "device_id",
      "seq",
      "device_name",
      "platform",
      "app_version",
      "installed_revision",
      "installed",
      "used",
      "sync_error",
    ]) ||
    p.schema_version !== 1 ||
    !uuid.test(p.device_id) ||
    !Number.isSafeInteger(p.seq) ||
    p.seq < 1
  )
    throw new ControlError(400, "invalid_receipt");
  for (const field of ["device_name", "platform", "app_version"])
    if (
      typeof p[field] !== "string" ||
      !p[field].trim() ||
      p[field].length > 100 ||
      /[\x00-\x1f]/.test(p[field])
    )
      throw new ControlError(400, "invalid_device");
  if (p.installed_revision !== null && !hex.test(p.installed_revision))
    throw new ControlError(400, "invalid_revision");
  if (
    p.sync_error !== null &&
    (typeof p.sync_error !== "string" ||
      !/^[a-zA-Z0-9_]{1,64}$/.test(p.sync_error))
  )
    throw new ControlError(400, "invalid_error");
  for (const [key, all] of [
    ["installed", true],
    ["used", false],
  ]) {
    if (
      !Array.isArray(p[key]) ||
      p[key].length > 3 ||
      (all && p[key].length !== 3)
    )
      throw new ControlError(400, "invalid_versions");
    const seen = new Set();
    for (const item of p[key]) {
      if (
        !exactKeys(
          item,
          key === "used"
            ? ["prompt_id", "version", "sha256", "at"]
            : ["prompt_id", "version", "sha256"],
        ) ||
        !IDS.includes(item.prompt_id) ||
        seen.has(item.prompt_id) ||
        !Number.isSafeInteger(item.version) ||
        item.version < 0 ||
        !hex.test(item.sha256) ||
        (key === "used" &&
          (!Number.isSafeInteger(item.at) ||
            item.at < 0 ||
            item.at > Date.now() + 300000))
      )
        throw new ControlError(400, "invalid_version");
      seen.add(item.prompt_id);
    }
  }
  return p;
}
export async function acceptReceipt(owner, identity, raw) {
  const p = validateReceipt(raw),
    now = Date.now(),
    sql = owner.ctx.storage.sql;
  const canonical = (value) =>
    Array.isArray(value)
      ? value.map(canonical)
      : value && typeof value === "object"
        ? Object.fromEntries(
            Object.keys(value)
              .sort()
              .map((k) => [k, canonical(value[k])]),
          )
        : value;
  const hash = await digest(JSON.stringify(canonical(p)));
  const known =
    p.installed_revision &&
    [
      ...sql.exec(
        "SELECT metadata FROM prompt_releases WHERE revision=?",
        p.installed_revision,
      ),
    ][0];
  if (known) {
    const expected = JSON.parse(known.metadata);
    if (
      expected.some(
        (e) =>
          !p.installed.some(
            (i) =>
              i.prompt_id === e.prompt_id &&
              i.version === e.version &&
              i.sha256 === e.sha256,
          ),
      )
    )
      throw new ControlError(409, "revision_content_mismatch");
  }
  return owner.ctx.storage.transactionSync(() => {
    const old = [
      ...sql.exec(
        "SELECT * FROM prompt_devices WHERE user_id=? AND device_id=?",
        identity.id,
        p.device_id,
      ),
    ][0];
    if (old && p.seq < old.seq)
      return { accepted: false, sequence: old.seq, reason: "superseded" };
    if (old && p.seq === old.seq && old.payload_hash !== hash)
      throw new ControlError(409, "sequence_conflict");
    sql.exec(
      "INSERT INTO prompt_users VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET email=excluded.email,name=excluded.name",
      identity.id,
      identity.email,
      identity.name,
      now,
    );
    if (old && p.seq === old.seq) {
      sql.exec(
        "UPDATE prompt_devices SET last_seen=? WHERE user_id=? AND device_id=?",
        now,
        identity.id,
        p.device_id,
      );
    } else {
      const previous = old && JSON.parse(old.payload);
      const installedAt =
        previous &&
        JSON.stringify(previous.installed) === JSON.stringify(p.installed)
          ? old.installed_at
          : now;
      sql.exec(
        "INSERT INTO prompt_devices VALUES (?,?,?,?,?,?,?,?) ON CONFLICT(user_id,device_id) DO UPDATE SET seq=excluded.seq,payload_hash=excluded.payload_hash,payload=excluded.payload,last_seen=excluded.last_seen,installed_at=excluded.installed_at",
        identity.id,
        p.device_id,
        p.seq,
        hash,
        JSON.stringify(p),
        old?.first_seen ?? now,
        now,
        installedAt,
      );
      sql.exec(
        "INSERT INTO prompt_receipts(user_id,device_id,received_at,seq,payload) VALUES (?,?,?,?,?)",
        identity.id,
        p.device_id,
        now,
        p.seq,
        JSON.stringify(p),
      );
    }
    return { accepted: true, sequence: p.seq, received_at: now };
  });
}
export function overview(
  owner,
  { query = "", state = "all", page = 1, limit = 50 } = {},
) {
  const sql = owner.ctx.storage.sql,
    now = Date.now(),
    revision = owner.record?.revision ?? "";
  const status = `CASE WHEN d.device_id IS NULL THEN 'unreported' WHEN json_extract(d.payload,'$.sync_error') IS NOT NULL THEN 'failed' WHEN json_extract(d.payload,'$.installed_revision')=? THEN 'current' ELSE 'pending' END`;
  const base = `SELECT u.id AS user_id,u.email,u.name,d.device_id,d.payload,d.last_seen,d.first_seen,d.installed_at,${status} AS sync_state,CASE WHEN d.last_seen>? THEN 1 ELSE 0 END AS online FROM prompt_users u LEFT JOIN prompt_devices d ON u.id=d.user_id`;
  const params = [revision, now - 900000];
  const summary = {
    users: [...sql.exec("SELECT count(*) AS n FROM prompt_users")][0].n,
    devices: 0,
    current: 0,
    pending: 0,
    failed: 0,
    unreported: 0,
    offline: 0,
  };
  for (const row of sql.exec(
    `SELECT sync_state,count(*) AS n,sum(CASE WHEN device_id IS NOT NULL THEN 1 ELSE 0 END) AS devices,sum(CASE WHEN device_id IS NOT NULL AND online=0 THEN 1 ELSE 0 END) AS offline FROM (${base}) GROUP BY sync_state`,
    ...params,
  )) {
    summary[row.sync_state] = row.n;
    summary.devices += row.devices;
    summary.offline += row.offline;
  }
  const filter = `(?='all' OR sync_state=? OR (?='offline' AND device_id IS NOT NULL AND online=0)) AND instr(lower(COALESCE(email,'')||' '||COALESCE(name,'')||' '||user_id||' '||COALESCE(json_extract(payload,'$.device_name'),'')||' '||COALESCE(device_id,'')),lower(?))>0`;
  const args = [...params, state, state, state, query];
  const total = [
    ...sql.exec(`SELECT count(*) AS n FROM (${base}) WHERE ${filter}`, ...args),
  ][0].n;
  const rows = [
    ...sql.exec(
      `SELECT * FROM (${base}) WHERE ${filter} ORDER BY COALESCE(email,user_id),device_id LIMIT ? OFFSET ?`,
      ...args,
      limit,
      (page - 1) * limit,
    ),
  ].map((r) => ({
    ...r,
    payload: undefined,
    ...(r.payload ? JSON.parse(r.payload) : {}),
    online: Boolean(r.online),
  }));
  return {
    revision: revision || null,
    release: owner.record?.bundle,
    source: owner.status,
    directory: owner.directoryStatus,
    summary,
    total,
    page,
    limit,
    rows,
    now,
  };
}
export async function providerRequest(
  env,
  path,
  { method = "GET", body, supabase = false, token } = {},
) {
  const base = supabase ? env.SUPABASE_URL : env.LANGFUSE_BASE_URL;
  if (!base || !base.startsWith("https://"))
    throw new ControlError(503, "provider_unconfigured");
  const controller = new AbortController(),
    timer = setTimeout(() => controller.abort(), 10000);
  try {
    const headers = supabase
      ? {
          apikey: env.SUPABASE_SECRET_KEY,
          Authorization: `Bearer ${token ?? env.SUPABASE_SECRET_KEY}`,
        }
      : {
          Authorization: `Basic ${btoa(`${env.LANGFUSE_PUBLIC_KEY}:${env.LANGFUSE_SECRET_KEY}`)}`,
        };
    if (body) headers["Content-Type"] = "application/json";
    const response = await fetch(new URL(path, base), {
      method,
      headers,
      body: body ? JSON.stringify(body) : undefined,
      redirect: "manual",
      signal: controller.signal,
    });
    if (!response.ok) {
      await response.body?.cancel();
      throw new ControlError(
        response.status === 401 || response.status === 403 ? 401 : 502,
        "provider_request_failed",
      );
    }
    return (await boundedJson(response)).value;
  } catch (error) {
    if (error instanceof ControlError) throw error;
    throw new ControlError(502, "provider_unavailable");
  } finally {
    clearTimeout(timer);
  }
}
export async function authenticateUser(request, env) {
  const auth = request.headers.get("Authorization");
  if (!auth?.startsWith("Bearer ") || auth.length > 12000)
    throw new ControlError(401, "authentication_required");
  const user = await providerRequest(env, "/auth/v1/user", {
    supabase: true,
    token: auth.slice(7),
  });
  if (!uuid.test(user.id) || user.is_anonymous)
    throw new ControlError(403, "invalid_user");
  return {
    id: user.id,
    email: user.email ?? null,
    name: String(
      user.user_metadata?.display_name ?? user.user_metadata?.full_name ?? "",
    ).slice(0, 100),
  };
}
export async function syncDirectory(owner) {
  if (owner.directoryInflight) return owner.directoryInflight;
  owner.directoryInflight = syncDirectoryOnce(owner);
  try {
    return await owner.directoryInflight;
  } finally {
    owner.directoryInflight = null;
  }
}
async function syncDirectoryOnce(owner) {
  const started = Date.now(),
    users = [];
  for (let page = 1; page <= 1000; page++) {
    const result = await providerRequest(
      owner.env,
      `/auth/v1/admin/users?page=${page}&per_page=100`,
      { supabase: true },
    );
    if (!Array.isArray(result.users))
      throw new ControlError(502, "invalid_directory");
    users.push(...result.users);
    if (result.users.length < 100) break;
    if (page === 1000) throw new ControlError(503, "directory_capacity");
  }
  const now = Date.now(),
    sql = owner.ctx.storage.sql;
  owner.ctx.storage.transactionSync(() => {
    for (const u of users)
      sql.exec(
        "INSERT INTO prompt_users VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE SET email=excluded.email,name=excluded.name,directory_at=excluded.directory_at",
        u.id,
        u.email ?? null,
        String(
          u.user_metadata?.display_name ?? u.user_metadata?.full_name ?? "",
        ).slice(0, 100),
        now,
      );
    // Auth deletion removes identifying metadata and associated device receipts.
    sql.exec(
      "DELETE FROM prompt_receipts WHERE user_id IN (SELECT id FROM prompt_users WHERE directory_at<?)",
      started,
    );
    sql.exec(
      "DELETE FROM prompt_devices WHERE user_id IN (SELECT id FROM prompt_users WHERE directory_at<?)",
      started,
    );
    sql.exec("DELETE FROM prompt_users WHERE directory_at<?", started);
    sql.exec(
      "DELETE FROM prompt_receipts WHERE received_at<?",
      now - 90 * 86400000,
    );
  });
  owner.directoryStatus = {
    last_success: now,
    last_attempt: now,
    last_error: null,
  };
  await owner.ctx.storage.put("directory_status", owner.directoryStatus);
  return { users: users.length, at: now };
}
export async function versions(owner, name) {
  if (!NAMES.includes(name)) throw new ControlError(404, "unknown_prompt");
  const list = await providerRequest(
    owner.env,
    `/api/public/v2/prompts?name=${encodeURIComponent(name)}&limit=100`,
  );
  return list.data?.find((p) => p.name === name) ?? { name, versions: [] };
}
export async function versionContent(owner, name, version) {
  if (!NAMES.includes(name) || !Number.isSafeInteger(version) || version < 1)
    throw new ControlError(400, "invalid_version");
  const payload = await providerRequest(
    owner.env,
    `/api/public/v2/prompts/${name}?version=${version}`,
  );
  validatePrompt(
    IDS[NAMES.indexOf(name)],
    { ...payload, labels: [owner.env.PROMPT_LABEL] },
    owner.env.PROMPT_LABEL,
  );
  return payload;
}
export async function promote(owner, { name, version, expected_revision }) {
  if (owner.publishing) throw new ControlError(409, "publication_in_progress");
  owner.publishing = true;
  const detail = JSON.stringify({ name, version, expected_revision });
  try {
    if (!(await owner.refresh(true)))
      throw new ControlError(503, "refresh_failed");
    if (owner.record?.revision !== expected_revision)
      throw new ControlError(409, "release_changed");
    await versionContent(owner, name, version);
    await providerRequest(
      owner.env,
      `/api/public/v2/prompts/${name}/versions/${version}`,
      { method: "PATCH", body: { newLabels: [owner.env.PROMPT_LABEL] } },
    );
    if (
      !(await owner.refresh(true)) ||
      owner.record.bundle.prompts.find(
        (p) => p.prompt_id === IDS[NAMES.indexOf(name)],
      )?.version !== version
    )
      throw new ControlError(503, "publication_unconfirmed");
    owner.ctx.storage.sql.exec(
      "INSERT INTO prompt_admin_audit(at,operation,detail,outcome) VALUES (?,?,?,?)",
      Date.now(),
      "publish",
      detail,
      "confirmed",
    );
    return { revision: owner.record.revision };
  } catch (error) {
    owner.ctx.storage.sql.exec(
      "INSERT INTO prompt_admin_audit(at,operation,detail,outcome) VALUES (?,?,?,?)",
      Date.now(),
      "publish",
      detail,
      error instanceof ControlError ? error.message : "failed",
    );
    throw error;
  } finally {
    owner.publishing = false;
  }
}
async function mac(secret, message) {
  const key = await crypto.subtle.importKey(
    "raw",
    encoder.encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"],
  );
  return [
    ...new Uint8Array(
      await crypto.subtle.sign("HMAC", key, encoder.encode(message)),
    ),
  ]
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}
export async function isAdmin(request, env) {
  if (!env.PROMPT_ADMIN_TOKEN) return false;
  const bearer = request.headers.get("Authorization")?.replace(/^Bearer /, "");
  if (
    bearer &&
    (await digest(bearer)) === (await digest(env.PROMPT_ADMIN_TOKEN))
  )
    return true;
  const cookie = request.headers
    .get("Cookie")
    ?.match(/(?:^|; )vestry_prompt_admin=([^;]+)/)?.[1];
  if (!cookie) return false;
  const [expires, signature] = cookie.split(".");
  return (
    /^\d+$/.test(expires) &&
    Number(expires) > Date.now() &&
    signature === (await mac(env.PROMPT_ADMIN_TOKEN, expires))
  );
}
export async function controlRoutes(request, env, owner) {
  const call = async (action, ...args) => {
    const result = await owner.control(action, args);
    if (result.error) throw new ControlError(result.status, result.error);
    return result.data;
  };
  const url = new URL(request.url),
    path = url.pathname;
  if (path === "/runtime/prompts/receipts" && request.method === "POST") {
    const identity = await authenticateUser(request, env);
    const p = (await boundedJson(request, 16000)).value;
    return json(await call("receipt", identity, p));
  }
  if (!path.startsWith("/admin/api/")) return null;
  if (
    request.method !== "GET" &&
    request.headers.get("Origin") &&
    request.headers.get("Origin") !== url.origin
  )
    throw new ControlError(403, "invalid_origin");
  if (path === "/admin/api/login" && request.method === "POST") {
    const body = (await boundedJson(request, 1024)).value;
    if (
      typeof body.token !== "string" ||
      !(await isAdmin(
        new Request(request.url, {
          headers: { Authorization: `Bearer ${body.token}` },
        }),
        env,
      ))
    )
      throw new ControlError(401, "invalid_credentials");
    const expires = String(Date.now() + 8 * 3600000),
      signature = await mac(env.PROMPT_ADMIN_TOKEN, expires);
    return new Response("{}", {
      headers: {
        "Content-Type": "application/json",
        "Cache-Control": "no-store",
        "Set-Cookie": `vestry_prompt_admin=${expires}.${signature}; HttpOnly; Secure; SameSite=Strict; Path=/admin; Max-Age=28800`,
      },
    });
  }
  if (!(await isAdmin(request, env)))
    throw new ControlError(401, "authentication_required");
  if (
    request.method === "POST" &&
    request.headers.get("X-Vestry-Admin") !== "1"
  )
    throw new ControlError(403, "csrf_header_required");
  if (path === "/admin/api/logout" && request.method === "POST")
    return new Response("{}", {
      headers: {
        "Set-Cookie":
          "vestry_prompt_admin=; HttpOnly; Secure; SameSite=Strict; Path=/admin; Max-Age=0",
        "Content-Type": "application/json",
      },
    });
  if (path === "/admin/api/overview" && request.method === "GET")
    return json(
      await call("overview", {
        query: (url.searchParams.get("q") ?? "").slice(0, 100),
        state: url.searchParams.get("state") ?? "all",
        page: Math.max(
          1,
          Math.min(10000, Number(url.searchParams.get("page")) || 1),
        ),
        limit: 50,
      }),
    );
  if (path === "/admin/api/directory" && request.method === "POST")
    return json(await call("directory"));
  if (path === "/admin/api/versions" && request.method === "GET")
    return json(await call("versions", url.searchParams.get("name")));
  if (path === "/admin/api/version" && request.method === "GET")
    return json(
      await call(
        "version",
        url.searchParams.get("name"),
        Number(url.searchParams.get("version")),
      ),
    );
  if (path === "/admin/api/publish" && request.method === "POST")
    return json(
      await call("publish", (await boundedJson(request, 2048)).value),
    );
  if (path === "/admin/api/history" && request.method === "GET")
    return json(
      await call(
        "history",
        url.searchParams.get("user"),
        url.searchParams.get("device"),
      ),
    );
  if (path === "/admin/api/audit" && request.method === "GET")
    return json(await call("audit"));
  return json({ error: "not_found" }, 404);
}
