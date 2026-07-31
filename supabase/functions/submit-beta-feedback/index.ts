import { createClient } from "npm:@supabase/supabase-js@2.106.2";

const CORS_HEADERS = {
	"Access-Control-Allow-Headers":
		"authorization, apikey, content-type, x-client-info",
	"Access-Control-Allow-Methods": "POST, OPTIONS",
	"Access-Control-Allow-Origin": "*",
};
const MAX_REQUEST_BYTES = 64 * 1024;

class PayloadTooLargeError extends Error {}

const categories = new Set(["bug", "idea", "question", "ai_response", "other"]);
const sources = new Set(["help_menu", "settings", "thumbs_down"]);
const reasons = new Set([
	"incorrect",
	"unclear",
	"missing_context",
	"tool_data_problem",
	"other",
]);
const diagnosticKeys = new Set([
	"schema_version",
	"app_version",
	"backend_version",
	"database_schema_version",
	"os_version",
	"architecture",
	"locale",
	"sidecar_state",
	"error_codes",
	"recent_events",
	"sentry_event_id",
]);
const contextKeys = new Set(["session_id", "interaction_id", "message_id"]);
const recentEventKeys = new Set([
	"name",
	"result",
	"error_code",
	"occurred_at",
]);
const telemetryEvents = new Set([
	"app_started",
	"app_ready",
	"app_start_failed",
	"auth_started",
	"auth_completed",
	"auth_failed",
	"onboarding_started",
	"onboarding_completed",
	"account_created",
	"import_started",
	"import_completed",
	"import_failed",
	"chat_run_started",
	"chat_run_completed",
	"chat_run_failed",
	"chat_run_cancelled",
	"proposal_reviewed",
	"feedback_opened",
	"feedback_submitted",
	"feedback_queued",
	"feedback_failed",
	"sidecar_start_failed",
	"sidecar_restarted",
	"update_available",
	"update_installed",
	"update_failed",
	"telemetry_preference_changed",
]);

type JsonRecord = Record<string, unknown>;

function json(body: unknown, status = 200): Response {
	return new Response(JSON.stringify(body), {
		status,
		headers: { ...CORS_HEADERS, "Content-Type": "application/json" },
	});
}

function defaultKey(
	name: "SUPABASE_PUBLISHABLE_KEYS" | "SUPABASE_SECRET_KEYS",
): string | null {
	const raw = Deno.env.get(name);
	if (!raw) return null;
	try {
		const parsed = JSON.parse(raw) as Record<string, string>;
		return parsed.default ?? Object.values(parsed)[0] ?? null;
	} catch {
		return null;
	}
}

function cleanString(value: unknown, max: number): string | null {
	if (typeof value !== "string") return null;
	const normalized = value.trim();
	return normalized ? normalized.slice(0, max) : null;
}

function isUuid(value: string): boolean {
	return /^[0-9a-f]{8}-[0-9a-f]{4}-[1-8][0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/i.test(
		value,
	);
}

function asRecord(value: unknown, label: string): JsonRecord {
	if (typeof value !== "object" || value === null || Array.isArray(value)) {
		throw new Error(`Invalid ${label}`);
	}
	return value as JsonRecord;
}

async function readRequestJson(request: Request): Promise<unknown> {
	const declaredLength = request.headers.get("content-length");
	if (declaredLength) {
		const parsedLength = Number(declaredLength);
		if (!Number.isFinite(parsedLength) || parsedLength < 0)
			throw new Error("Invalid content length");
		if (parsedLength > MAX_REQUEST_BYTES) throw new PayloadTooLargeError();
	}
	if (!request.body) throw new Error("Missing JSON body");

	const reader = request.body.getReader();
	const decoder = new TextDecoder();
	let totalBytes = 0;
	let raw = "";
	try {
		while (true) {
			const { done, value } = await reader.read();
			if (done) break;
			totalBytes += value.byteLength;
			if (totalBytes > MAX_REQUEST_BYTES) {
				await reader.cancel();
				throw new PayloadTooLargeError();
			}
			raw += decoder.decode(value, { stream: true });
		}
		raw += decoder.decode();
	} finally {
		reader.releaseLock();
	}
	return JSON.parse(raw);
}

function validateRecentEvents(value: unknown): JsonRecord[] {
	if (value == null) return [];
	if (!Array.isArray(value) || value.length > 20)
		throw new Error("Invalid recent events");
	return value.map((candidate) => {
		const event = asRecord(candidate, "recent event");
		for (const key of Object.keys(event)) {
			if (!recentEventKeys.has(key))
				throw new Error(`Unsupported recent event key: ${key}`);
		}
		const name = cleanString(event.name, 64);
		const occurredAt = cleanString(event.occurred_at, 40);
		if (
			!name ||
			!telemetryEvents.has(name) ||
			!occurredAt ||
			Number.isNaN(Date.parse(occurredAt))
		) {
			throw new Error("Invalid recent event");
		}
		return {
			name,
			occurred_at: occurredAt,
			...(cleanString(event.result, 64)
				? { result: cleanString(event.result, 64) }
				: {}),
			...(cleanString(event.error_code, 64)
				? { error_code: cleanString(event.error_code, 64) }
				: {}),
		};
	});
}

function validateContext(value: unknown): JsonRecord | null {
	if (value == null) return null;
	const input = asRecord(value, "feedback context");
	for (const key of Object.keys(input)) {
		if (!contextKeys.has(key))
			throw new Error(`Unsupported feedback context key: ${key}`);
	}
	const context = Object.fromEntries(
		[...contextKeys].flatMap((key) => {
			const field = cleanString(input[key], 128);
			return field ? [[key, field]] : [];
		}),
	);
	return Object.keys(context).length ? context : null;
}

function validateDiagnostics(value: unknown): JsonRecord | null {
	if (value == null) return null;
	const input = asRecord(value, "diagnostics");
	for (const key of Object.keys(input)) {
		if (!diagnosticKeys.has(key))
			throw new Error(`Unsupported diagnostic key: ${key}`);
	}
	if (input.schema_version !== 1)
		throw new Error("Invalid diagnostics schema version");
	const errorCodes = input.error_codes;
	if (!Array.isArray(errorCodes) || errorCodes.length > 20) {
		throw new Error("Invalid diagnostic error codes");
	}
	const cleanErrorCodes = errorCodes.map((value) => {
		const code = cleanString(value, 64);
		if (!code || !/^[a-z0-9_.:-]+$/i.test(code))
			throw new Error("Invalid diagnostic error code");
		return code;
	});
	const output: JsonRecord = {
		schema_version: 1,
		error_codes: cleanErrorCodes,
		recent_events: validateRecentEvents(input.recent_events),
	};
	for (const [key, max] of [
		["app_version", 64],
		["backend_version", 64],
		["database_schema_version", 64],
		["os_version", 64],
		["architecture", 32],
		["locale", 32],
		["sidecar_state", 32],
		["sentry_event_id", 64],
	] as const) {
		const field = cleanString(input[key], max);
		if (field) output[key] = field;
	}
	const serialized = JSON.stringify(output);
	if (serialized.length > 12_000) throw new Error("Diagnostics are too large");
	return output;
}

function slackEscape(value: unknown): string {
	return String(value ?? "unknown")
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;");
}

async function notifySlack(feedback: JsonRecord): Promise<void> {
	const webhook = Deno.env.get("SLACK_BETA_FEEDBACK_WEBHOOK_URL");
	if (!webhook) throw new Error("Slack webhook is not configured");
	const response = await fetch(webhook, {
		method: "POST",
		signal: AbortSignal.timeout(5_000),
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({
			text: `New Vestry beta feedback ${slackEscape(feedback.short_id)}`,
			blocks: [
				{
					type: "section",
					text: {
						type: "mrkdwn",
						text: `*New beta feedback ${slackEscape(feedback.short_id)}*\nCategory: ${slackEscape(feedback.category)}\nSource: ${slackEscape(feedback.source)}\nStatus: ${slackEscape(feedback.status)}\nApp: ${slackEscape(feedback.app_version)} · ${slackEscape(feedback.platform)}\nContact requested: ${feedback.allow_contact ? "yes" : "no"} · Diagnostics: ${feedback.diagnostics_included ? "included" : "not included"}`,
					},
				},
			],
		}),
	});
	if (!response.ok) throw new Error(`Slack returned ${response.status}`);
}

Deno.serve(async (request) => {
	if (request.method === "OPTIONS")
		return new Response("ok", { headers: CORS_HEADERS });
	if (request.method !== "POST")
		return json({ error: "Method not allowed" }, 405);
	if (!request.headers.get("content-type")?.toLowerCase().includes("application/json"))
		return json({ error: "Content-Type must be application/json" }, 415);

	const url = Deno.env.get("SUPABASE_URL");
	const publishableKey =
		defaultKey("SUPABASE_PUBLISHABLE_KEYS") ??
		Deno.env.get("SUPABASE_ANON_KEY");
	const secretKey =
		defaultKey("SUPABASE_SECRET_KEYS") ??
		Deno.env.get("SUPABASE_SERVICE_ROLE_KEY");
	const authorization = request.headers.get("Authorization");
	if (!url || !publishableKey || !secretKey || !authorization) {
		return json({ error: "Feedback service is unavailable" }, 503);
	}

	const userClient = createClient(url, publishableKey, {
		global: { headers: { Authorization: authorization } },
		auth: { persistSession: false, autoRefreshToken: false },
	});
	const { data: userData, error: userError } = await userClient.auth.getUser();
	if (userError || !userData.user) return json({ error: "Unauthorized" }, 401);

	let body: JsonRecord;
	try {
		body = asRecord(await readRequestJson(request), "JSON body");
	} catch (error) {
		if (error instanceof PayloadTooLargeError)
			return json({ error: "Feedback payload is too large" }, 413);
		return json({ error: "Invalid JSON" }, 400);
	}

	const idempotencyKey = cleanString(body.idempotency_key, 36);
	const category = cleanString(body.category, 32);
	const source = cleanString(body.source, 32);
	const reasonList: string[] = [];
	if (Array.isArray(body.reasons)) {
		for (const candidate of body.reasons) {
			if (typeof candidate !== "string") continue;
			const next = candidate.trim();
			if (!next || reasonList.includes(next)) continue;
			reasonList.push(next);
		}
	}
	if (reasonList.length === 0) {
		const legacy = cleanString(body.reason, 128);
		if (legacy) {
			for (const part of legacy.split(",")) {
				const next = part.trim();
				if (!next || reasonList.includes(next)) continue;
				reasonList.push(next);
			}
		}
	}
	const reason = reasonList.length > 0 ? reasonList.join(",") : null;
	const message = cleanString(body.message, 5000);
	if (
		!idempotencyKey ||
		!isUuid(idempotencyKey) ||
		!category ||
		!categories.has(category) ||
		!source ||
		!sources.has(source)
	) {
		return json({ error: "Invalid feedback metadata" }, 400);
	}
	if (!message) return json({ error: "Feedback message is required" }, 400);
	if (reasonList.some((item) => !reasons.has(item)))
		return json({ error: "Invalid feedback reason" }, 400);
	if (reason && category !== "ai_response")
		return json({ error: "Feedback reason requires an AI response" }, 400);
	if (source === "thumbs_down" && category !== "ai_response")
		return json({ error: "Thumbs-down feedback must reference an AI response" }, 400);

	let diagnostics: JsonRecord | null;
	let context: JsonRecord | null;
	try {
		diagnostics = validateDiagnostics(body.diagnostics);
		context = validateContext(body.context);
	} catch (error) {
		return json(
			{
				error:
					error instanceof Error ? error.message : "Invalid feedback payload",
			},
			400,
		);
	}

	const admin = createClient(url, secretKey, {
		auth: { persistSession: false, autoRefreshToken: false },
	});
	const { data: duplicate, error: duplicateError } = await admin
		.from("beta_feedback")
		.select("id, short_id, created_at")
		.eq("user_id", userData.user.id)
		.eq("idempotency_key", idempotencyKey)
		.maybeSingle();
	if (duplicateError)
		return json({ error: "Could not check feedback receipt" }, 500);
	if (duplicate) {
		return json({
			id: duplicate.id,
			shortId: duplicate.short_id,
			state: "received",
			createdAt: duplicate.created_at,
		});
	}

	const oneHourAgo = new Date(Date.now() - 60 * 60 * 1000).toISOString();
	const { count, error: countError } = await admin
		.from("beta_feedback")
		.select("id", { count: "exact", head: true })
		.eq("user_id", userData.user.id)
		.gte("created_at", oneHourAgo);
	if (countError)
		return json({ error: "Could not apply feedback rate limit" }, 500);
	if ((count ?? 0) >= 5)
		return json({ error: "Too many feedback submissions" }, 429);

	const id = crypto.randomUUID();
	const shortId = `FB-${id.replaceAll("-", "").slice(0, 8).toUpperCase()}`;
	const row = {
		id,
		user_id: userData.user.id,
		idempotency_key: idempotencyKey,
		short_id: shortId,
		category,
		source,
		reason,
		context,
		message,
		allow_contact: body.allow_contact === true,
		diagnostics_included: diagnostics !== null,
		app_version: cleanString(body.app_version, 64),
		build_sha: cleanString(body.build_sha, 64),
		platform: cleanString(body.platform, 32),
		architecture: cleanString(body.architecture, 32),
		locale: cleanString(body.locale, 32),
		installation_id: (() => {
			const value = cleanString(body.installation_id, 36);
			return value && isUuid(value) ? value : null;
		})(),
	};
	const { data: persisted, error: insertError } = await admin.rpc(
		"submit_beta_feedback_record",
		{ p_feedback: row, p_diagnostics: diagnostics },
	);
	if (insertError) {
		if (insertError.message.includes("feedback_rate_limited")) {
			return json({ error: "Too many feedback submissions" }, 429);
		}
		return json({ error: "Could not save feedback" }, 500);
	}

	let persistedResult: JsonRecord;
	let inserted: JsonRecord;
	try {
		persistedResult = asRecord(persisted, "stored feedback result");
		inserted = asRecord(persistedResult.feedback, "stored feedback");
	} catch {
		return json({ error: "Could not read saved feedback" }, 500);
	}
	const persistedId = cleanString(inserted.id, 36);
	const persistedShortId = cleanString(inserted.short_id, 64);
	const persistedCreatedAt = cleanString(inserted.created_at, 64);
	if (
		!persistedId ||
		!isUuid(persistedId) ||
		!persistedShortId ||
		!persistedCreatedAt
	) {
		return json({ error: "Could not read saved feedback" }, 500);
	}
	if (persistedResult.was_created !== true) {
		return json({
			id: persistedId,
			shortId: persistedShortId,
			state: "received",
			createdAt: persistedCreatedAt,
		});
	}

	let state: "received" | "queued_for_notification" = "queued_for_notification";
	try {
		await notifySlack(inserted);
		const { error: deliveredUpdateError } = await admin
			.from("beta_feedback_notification_outbox")
			.update({
				state: "delivered",
				attempts: 1,
				delivered_at: new Date().toISOString(),
				last_error: null,
				updated_at: new Date().toISOString(),
			})
			.eq("feedback_id", persistedId);
		if (deliveredUpdateError)
			throw new Error("Could not record Slack delivery");
		state = "received";
	} catch (error) {
		await admin
			.from("beta_feedback_notification_outbox")
			.update({
				attempts: 1,
				last_error:
					error instanceof Error
						? error.message.slice(0, 300)
						: "Slack delivery failed",
				next_attempt_at: new Date(Date.now() + 60_000).toISOString(),
				updated_at: new Date().toISOString(),
			})
			.eq("feedback_id", persistedId);
	}

	return json(
		{
			id: persistedId,
			shortId: persistedShortId,
			state,
			createdAt: persistedCreatedAt,
		},
		201,
	);
});
