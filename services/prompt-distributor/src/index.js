import { DurableObject } from "cloudflare:workers";
import {
  boundedJson,
  digest,
  failureCode,
  fetchRelease,
  NAMES,
  validateBundle,
  verifySignature,
} from "./protocol.js";
import * as control from "./control.js";

const BASE = "/runtime/prompts";
const json = (value, status = 200, headers = {}) =>
  Response.json(value, {
    status,
    headers: { "Cache-Control": "no-store", ...headers },
  });

export class PromptRelease extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.record = null;
    this.status = { last_success: null, last_error: null };
    this.inflight = null;
    this.refreshAgain = false;
    this.directoryStatus = { last_success: null, last_error: null };
    ctx.blockConcurrencyWhile(async () => {
      control.initializeControl(ctx);
      this.directoryStatus =
        (await ctx.storage.get("directory_status")) ?? this.directoryStatus;
      const record = await ctx.storage.get("release");
      this.status = (await ctx.storage.get("status")) ?? this.status;
      if (record) {
        try {
          const bundle = validateBundle(record.bundle, env.PROMPT_LABEL);
          if ((await digest(JSON.stringify(bundle))) !== record.revision)
            throw new Error("checksum");
          this.record = { bundle, revision: record.revision };
          await control.rememberRelease(ctx, this.record);
        } catch {
          this.status.last_error = "stored_release_invalid";
        }
      }
    });
  }

  async refresh(force = false) {
    if (this.inflight) {
      if (force) this.refreshAgain = true;
      return this.inflight;
    }
    this.inflight = (async () => {
      let ok = false;
      do {
        this.refreshAgain = false;
        try {
          const bundle = await fetchRelease(this.env);
          const revision = await digest(JSON.stringify(bundle));
          if (revision !== this.record?.revision) {
            const record = { bundle, revision };
            // Commit before broadcasting; an evicted object restores this version.
            await this.ctx.storage.put("release", record);
            this.record = record;
            await control.rememberRelease(this.ctx, record);
            for (const socket of this.ctx.getWebSockets()) {
              try {
                socket.send(JSON.stringify({ revision }));
              } catch {
                socket.close(1011, "Reconnect");
              }
            }
            console.log(
              JSON.stringify({
                event: "prompt_release_updated",
                revision,
                versions: Object.fromEntries(
                  bundle.prompts.map((p) => [p.prompt_id, p.version]),
                ),
              }),
            );
          }
          this.status = { last_success: Date.now(), last_error: null };
          ok = true;
        } catch (error) {
          // Never include exception strings: upstream URLs/headers may contain credentials.
          this.status.last_error = failureCode(error);
          console.warn(
            JSON.stringify({
              event: "prompt_refresh_failed",
              reason: this.status.last_error,
            }),
          );
          ok = false;
        }
        await this.ctx.storage.put("status", this.status);
      } while (this.refreshAgain);
      return ok;
    })();
    try {
      return await this.inflight;
    } finally {
      this.inflight = null;
    }
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (
      url.searchParams.get("contract_version") !== "1" ||
      url.searchParams.get("label") !== this.env.PROMPT_LABEL
    )
      return json({ error: "incompatible_contract" }, 409);
    if (!this.record) await this.refresh();
    else if (
      !this.status.last_success ||
      Date.now() - this.status.last_success > 60_000
    )
      this.ctx.waitUntil(this.refresh());
    if (!this.record)
      return json({ error: "release_unavailable" }, 503, {
        "Retry-After": "30",
      });
    if (url.pathname === `${BASE}/events`) {
      if (request.headers.get("Upgrade")?.toLowerCase() !== "websocket")
        return json({ error: "websocket_required" }, 426);
      if (this.ctx.getWebSockets().length >= 10_000)
        return json({ error: "connection_capacity" }, 503, {
          "Retry-After": "60",
        });
      const [client, server] = Object.values(new WebSocketPair());
      this.ctx.acceptWebSocket(server);
      // Always send current revision on connect: closes initial fetch/watch races.
      server.send(JSON.stringify({ revision: this.record.revision }));
      return new Response(null, { status: 101, webSocket: client });
    }
    const headers = {
      ETag: `"${this.record.revision}"`,
      "Cache-Control": "no-store",
      "X-Prompt-Source-State": this.status.last_error ? "stale" : "current",
    };
    if (request.headers.get("If-None-Match") === headers.ETag)
      return new Response(null, { status: 304, headers });
    return json(this.record.bundle, 200, headers);
  }

  webSocketMessage(socket) {
    socket.close(1008, "Read-only subscription");
  }
  webSocketClose(socket, code, reason) {
    socket.close(code, reason);
  }
  webSocketError(socket) {
    socket.close(1011, "Reconnect");
  }

  async maintainDirectory(force = false) {
    if (
      !force &&
      Date.now() -
        (this.directoryStatus.last_attempt ??
          this.directoryStatus.last_success ??
          0) <
        900000
    )
      return;
    this.directoryStatus.last_attempt = Date.now();
    try {
      return await control.syncDirectory(this);
    } catch (error) {
      this.directoryStatus.last_error = "directory_sync_failed";
      await this.ctx.storage.put("directory_status", this.directoryStatus);
      if (force) throw error;
    }
  }

  async control(action, args = []) {
    try {
      let data;
      if (action === "receipt")
        data = await control.acceptReceipt(this, ...args);
      else if (action === "overview") {
        if (!this.record) await this.refresh();
        await this.maintainDirectory();
        data = control.overview(this, ...args);
      } else if (action === "directory")
        data = await this.maintainDirectory(true);
      else if (action === "versions")
        data = await control.versions(this, ...args);
      else if (action === "version")
        data = await control.versionContent(this, ...args);
      else if (action === "publish")
        data = await control.promote(this, ...args);
      else if (action === "history")
        data = [
          ...this.ctx.storage.sql.exec(
            "SELECT received_at,seq,payload FROM prompt_receipts WHERE user_id=? AND device_id=? ORDER BY id DESC LIMIT 100",
            ...args,
          ),
        ].map((r) => ({ ...r, payload: JSON.parse(r.payload) }));
      else if (action === "audit")
        data = [
          ...this.ctx.storage.sql.exec(
            "SELECT * FROM prompt_admin_audit ORDER BY id DESC LIMIT 100",
          ),
        ];
      else throw new control.ControlError(404, "not_found");
      return { data };
    } catch (error) {
      if (action === "directory") {
        this.directoryStatus.last_error = "directory_sync_failed";
        await this.ctx.storage.put("directory_status", this.directoryStatus);
      }
      return {
        error:
          error instanceof control.ControlError
            ? error.message
            : "operation_failed",
        status: error instanceof control.ControlError ? error.status : 500,
      };
    }
  }
}

function owner(env) {
  // A stable, explicitly versioned owner. New contracts must coexist with v1.
  return env.PROMPTS.get(
    env.PROMPTS.idFromName(`contract-1:${env.PROMPT_LABEL}`),
  );
}

export default {
  async fetch(request, env) {
    const path = new URL(request.url).pathname;
    if (path.startsWith("/admin/api/") || path === `${BASE}/receipts`) {
      try {
        return (
          (await control.controlRoutes(request, env, owner(env))) ??
          json({ error: "not_found" }, 404)
        );
      } catch (error) {
        return json(
          {
            error:
              error instanceof control.ControlError
                ? error.message
                : "invalid_request",
          },
          error instanceof control.ControlError ? error.status : 400,
        );
      }
    }
    if (path === "/admin" || path.startsWith("/admin/"))
      return env.ASSETS.fetch(request);
    if (path === `${BASE}/webhook` && request.method === "POST") {
      if (!env.LANGFUSE_WEBHOOK_SECRET)
        return json({ error: "webhook_unconfigured" }, 503);
      let body;
      try {
        body = await boundedJson(request);
      } catch {
        return json({ error: "invalid_payload" }, 400);
      }
      if (
        !(await verifySignature(
          body.bytes,
          request.headers.get("x-langfuse-signature"),
          env.LANGFUSE_WEBHOOK_SECRET,
        ))
      )
        return json({ error: "invalid_signature" }, 401);
      const event = body.value;
      if (
        event?.apiVersion === "v1" &&
        event.type === "prompt-version" &&
        ["created", "updated", "deleted"].includes(event.action) &&
        NAMES.includes(event.prompt?.name)
      ) {
        // Reread current labels, never install possibly stale webhook contents.
        if (!(await owner(env).refresh(true)))
          return json({ error: "refresh_failed" }, 503, {
            "Retry-After": "30",
          });
      }
      return json({ accepted: true }, 202);
    }
    if (request.method === "GET" && [BASE, `${BASE}/events`].includes(path))
      return owner(env).fetch(request);
    return json({ error: "not_found" }, 404);
  },
  async scheduled(_event, env, ctx) {
    // Reconcile missed webhook delivery once per minute, once globally—not per device.
    ctx.waitUntil(
      Promise.all([owner(env).refresh(), owner(env).maintainDirectory()]),
    );
  },
};
