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

- AI providers (xAI, Google Gemini, Z.ai, and configured alternatives): the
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

- Supabase Singapore (AWS ap-southeast-1): sign-in, access validation, account
  identifiers, and beta feedback the user explicitly submits. The current
  us-west-2 project is a development project and must not receive invited-beta
  user data.
- PostHog EU: optional allowlisted pseudonymous product events; no screen
  recording or free-form prompt/ledger fields
- Sentry DE: optional scrubbed crash metadata; screenshots, native minidumps,
  local paths, attachments, conversation text, and free-form financial values
  are disabled or removed before sending

Optional analytics and crash reporting default to off and do not initialize
until the user has seen the notice and explicitly enables each purpose.

## User controls

- Privacy and diagnostics settings independently control PostHog and Sentry
- Feedback can be reviewed without diagnostics before submission
- Encrypted exports use a user-chosen passphrase and can move data to another
  Mac
- Restore verifies the encrypted archive and creates a safety snapshot before
  replacing local data

## Published notice requirements

The invited-beta and stable-release Privacy Notice and Hong Kong PICS must
identify the actual Supabase project region, the retention periods contracted
for Supabase, PostHog, and Sentry, and one working privacy-request channel.
Both releases are blocked until the packaged app connects only to the
Singapore project and the migration has been verified. Provider-account
features must link to or name the selected provider's region, retention, and
deletion controls. A release is also blocked if any of those values is still
unknown; this inventory deliberately does not invent deployment facts that are
not present in public runtime configuration.

Any release that changes a provider, region, event allowlist, crash payload,
retention rule, or backup content must update this inventory and the in-app
notice in the same change.
