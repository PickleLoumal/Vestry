# Vestry Desktop data processing inventory

This inventory is the source of truth for product copy and release review. It
describes the desktop build's actual data flows; it is not a substitute for
the entity-specific privacy policy and terms supplied with a public release.

## Stored locally

- Ledger and RAG PostgreSQL databases
- Imported and uploaded files
- Automation definitions and local runtime data
- Session secrets and encrypted AI-provider credentials
- Telemetry preferences, local logs, queued feedback, and automatic migration
  snapshots

Local data remains until the user deletes it, restores another backup, or
removes the application data directory. Automatic local migration/restore
snapshots retain the five newest archives. Queued beta feedback expires after
at most seven days.

## Sent only when the user invokes a cloud-dependent feature

- AI providers (xAI, Google Gemini, Z.ai / GLM, DeepSeek, Qwen, and configured alternatives): the
  prompt, selected ledger context, tool outputs, and conversation state needed
  to produce the requested response
- Voyage or another configured embedding provider: text selected for remote
  embedding
- Search and market-data providers: search queries, ticker symbols, and the
  minimum request parameters needed for the lookup

Those providers process data under the user's provider account, region,
retention settings, and provider terms. Vestry must not claim that all
financial data remains on-device while these features are enabled.

## Vestry-operated services

- Supabase United States (AWS us-west-2): sign-in, access validation, account
  identifiers, and authentication events only. This is the published
  invited-beta Auth region; a later migration must update the public notice and
  packaged configuration before user traffic moves.
- Vestry hosted FastAPI and PostgreSQL: beta feedback the user explicitly
  submits, optional allowlisted diagnostics, and private notification delivery
  state. Feedback is deleted no later than 12 months after receipt.
- Sentry DE: optional product metrics, AI usage aggregates, and detailed error
  reports linked to the signed-in account ID and username. Error reports retain
  original exception text, cause chains, source context and paths, breadcrumbs,
  request/run/session identifiers, and API error responses. Exception messages
  may contain business values involved in the failure. Credentials are redacted;
  request bodies, local variables, bulk prompt/tool payloads, attachments,
  screenshots, replay and native minidumps remain excluded.

Optional analytics and crash reporting are selected by default in the first privacy notice.
Collection starts only after the user saves those choices; existing opt-outs remain unchanged. The sidecar may
configure a dormant Sentry client before consent, but no metric or crash event
may leave the device unless the main-process-owned consent file enables that
specific purpose. Preference changes take effect without restarting the local
database or API.

## User controls

- Privacy and diagnostics settings independently control product metrics and
  crash reports within Sentry
- Feedback can be reviewed without diagnostics before submission
- Encrypted exports use a user-chosen passphrase and can move data to another
  Mac
- Restore verifies the encrypted archive and creates a safety snapshot before
  replacing local data

## Published notice requirements

The invited-beta and stable-release Privacy Notice and Hong Kong PICS must
identify the actual Supabase Auth project region, the Vestry feedback hosting
region, the applicable retention periods, and one working privacy-request
channel.
Both releases are blocked until the packaged app connects only to the project
and region named in the published notice. Provider-account features must link
to or name the selected provider's region, retention, and deletion controls. A
release is also blocked if any of those values is still unknown; this inventory
deliberately does not invent deployment facts that are not present in public
runtime configuration.

Any release that changes a provider, region, event allowlist, crash payload,
retention rule, or backup content must update this inventory and the in-app
notice in the same change.
