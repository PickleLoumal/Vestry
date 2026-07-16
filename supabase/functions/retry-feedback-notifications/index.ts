import { createClient } from "npm:@supabase/supabase-js@2.106.2";

function defaultSecretKey(): string | null {
	const raw = Deno.env.get("SUPABASE_SECRET_KEYS");
	if (raw) {
		try {
			const parsed = JSON.parse(raw) as Record<string, string>;
			return parsed.default ?? Object.values(parsed)[0] ?? null;
		} catch {
			// Fall through to the legacy key.
		}
	}
	return Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? null;
}

function json(body: unknown, status = 200): Response {
	return Response.json(body, { status });
}

function slackEscape(value: unknown): string {
	return String(value ?? "unknown")
		.replaceAll("&", "&amp;")
		.replaceAll("<", "&lt;")
		.replaceAll(">", "&gt;");
}

Deno.serve(async (request) => {
	if (request.method !== "POST")
		return json({ error: "Method not allowed" }, 405);
	const expectedSecret = Deno.env.get("FEEDBACK_RETRY_SECRET");
	if (
		!expectedSecret ||
		request.headers.get("x-feedback-retry-secret") !== expectedSecret
	) {
		return json({ error: "Unauthorized" }, 401);
	}

	const url = Deno.env.get("SUPABASE_URL");
	const key = defaultSecretKey();
	const webhook = Deno.env.get("SLACK_BETA_FEEDBACK_WEBHOOK_URL");
	if (!url || !key || !webhook)
		return json({ error: "Retry service is unavailable" }, 503);
	const admin = createClient(url, key, {
		auth: { persistSession: false, autoRefreshToken: false },
	});
	const { data: pending, error } = await admin.rpc(
		"claim_beta_feedback_notifications",
		{ p_limit: 20 },
	);
	if (error) return json({ error: "Could not read notification queue" }, 500);

	let delivered = 0;
	let queueUpdateFailures = 0;
	for (const item of pending ?? []) {
		const feedback = item.feedback;
		if (!feedback) continue;
		const attempts = Number(item.attempts);
		try {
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
			const { error: updateError } = await admin
				.from("beta_feedback_notification_outbox")
				.update({
					state: "delivered",
					attempts,
					delivered_at: new Date().toISOString(),
					last_error: null,
					updated_at: new Date().toISOString(),
				})
				.eq("feedback_id", item.feedback_id);
			if (updateError) {
				queueUpdateFailures += 1;
				continue;
			}
			delivered += 1;
		} catch (deliveryError) {
			const exhausted = attempts >= 8;
			const delayMinutes = Math.min(60, 2 ** attempts);
			const { error: updateError } = await admin
				.from("beta_feedback_notification_outbox")
				.update({
					state: exhausted ? "failed" : "pending",
					attempts,
					last_error:
						deliveryError instanceof Error
							? deliveryError.message.slice(0, 300)
							: "Slack delivery failed",
					next_attempt_at: new Date(
						Date.now() + delayMinutes * 60_000,
					).toISOString(),
					updated_at: new Date().toISOString(),
				})
				.eq("feedback_id", item.feedback_id);
			if (updateError) queueUpdateFailures += 1;
		}
	}
	return json(
		{ processed: pending?.length ?? 0, delivered, queueUpdateFailures },
		queueUpdateFailures ? 500 : 200,
	);
});
