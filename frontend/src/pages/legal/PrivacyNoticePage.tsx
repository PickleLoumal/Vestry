import { Link } from 'react-router'
import { LegalPageShell, LegalSection } from './LegalPageShell'

export function PrivacyNoticePage() {
  return (
    <LegalPageShell
      title="Privacy notice"
      description="How Vestry handles information in the invited beta of its macOS application."
      updatedAt="22 October 2026"
    >
      <LegalSection title="A local-first application">
        <p>
          Vestry stores your ledger, transactions, uploaded files, conversations, automations,
          memories, and local backups on your Mac. Opening the application does not upload this
          content to Vestry.
        </p>
        <p>
          Network-dependent features send only the information needed to perform the action you
          request. For example, an AI request may include your prompt and relevant financial
          context, while a market-data request includes the requested symbol and date range.
        </p>
      </LegalSection>

      <LegalSection title="Account and beta access">
        <p>
          Vestry uses Supabase Auth to create and protect your account, maintain your signed-in
          session, and verify beta access. This service processes your email address, account
          identifier, and authentication events. The current beta project is hosted in the United
          States on AWS <code>us-west-2</code>. Vestry does not receive or store your password in
          plaintext.
        </p>
      </LegalSection>

      <LegalSection title="Diagnostics and product analytics">
        <p>
          Product analytics and crash reporting are separate, optional controls, selected by default
          in the first privacy notice. You can turn either off before continuing. Collection begins
          only after you save your choices; previous choices are preserved. You can change either
          choice at any time in <strong>Settings → Data controls</strong>.
        </p>
        <p>
          When enabled, Vestry sends product metrics or detailed errors, runtime execution traces,
          and structured diagnostic logs to Sentry&apos;s Germany-hosted service. Error reports can
          include your account ID and username, original exception messages, API error responses,
          operation history, request and run identifiers, tool names and call IDs, model usage,
          execution timings, file paths, and stack traces with source context. Diagnostic conversion
          does not comprehensively filter fields or free text. Request context, error responses, and
          uploaded bytes can contain financial information or credentials. Do not assume sensitive
          content has been removed. Retention follows the Sentry project and service configuration
          for the deployment; this notice does not guarantee deletion after a fixed 30-day period.
        </p>
      </LegalSection>

      <LegalSection title="Feedback">
        <p>
          Feedback is sent only when you choose to submit it. It can include the category, message,
          your account identity, and any diagnostics you review and attach. Feedback goes directly
          to Sentry even if automatic crash reporting is disabled. Session and tool references are
          included only when you attach diagnostics. Do not include passwords, account numbers, API
          keys, or information that is not needed to understand your request.
        </p>
        <p>
          Unsent feedback queued on your Mac is limited to 20 items and is removed after no more
          than seven days.
        </p>
        <p>
          Submitted feedback and attached diagnostics are stored in Sentry. Retention follows the
          Sentry project and service configuration for the deployment.
        </p>
      </LegalSection>

      <LegalSection title="Service providers">
        <p>
          Vestry uses service providers to deliver its features and operational updates: Supabase for account
          access, Sentry for submitted feedback and optional diagnostics, configured AI providers
          for AI requests, data providers for search or market-data requests, and GitHub Releases
          for signed application updates. These providers receive standard network metadata in
          addition to the minimum request data needed for their service.
        </p>
        <p>
          Source and subscription icons can contact Google&apos;s favicon service, jsDelivr, or
          Apple metadata and artwork services. These requests can include the requested domain,
          brand, app identifier, or image and your IP address. Displaying an external HTTPS profile
          photo contacts its host. These image requests are separate from the Desktop analytics
          switches.
        </p>
        <p>
          The documentation website uses Vercel Analytics independently of Desktop privacy
          preferences. It removes URL query strings and fragments before recording page paths.
        </p>
        <p>
          Cloudflare distributes Vestry-authored instructions managed in Langfuse. Signed-in
          desktop installations report account and generated device IDs, platform, app version,
          installed and last-used instruction versions and hashes, timestamps, and synchronization
          error codes. Administrators can associate these receipts with the account email and
          display name from Supabase to diagnose missed updates. This operational channel is
          separate from optional analytics; receipts contain no financial records, conversation
          content, model responses, or user-authored prompts. Change history is retained for
          ninety days. Latest device state remains until account deletion is reconciled by the
          next successful account-directory synchronization.
        </p>
        <p>Vestry does not sell personal data or use beta data for targeted advertising.</p>
      </LegalSection>

      <LegalSection title="Retention and control">
        <ul className="list-disc space-y-2 pl-5">
          <li>
            Local application data remains until removed through its owning feature. Conversation
            and tool records can grow over time; model-context compaction does not automatically
            erase saved history or reclaim disk space. Deleting the app does not remove its data
            directory or your exported backups.
          </li>
          <li>
            Account and authentication records remain while your account is active and through the
            published deletion process.
          </li>
          <li>
            Sentry diagnostics follow the deployed project and service retention configuration.
          </li>
          <li>Local feedback waiting to retry is retained for no more than seven days.</li>
          <li>Submitted feedback is retained for no more than 12 months.</li>
        </ul>
        <p>
          You can reset Vestry&apos;s pseudonymous installation identifier, change diagnostics
          choices, export an encrypted local backup, and request access, correction, or deletion of
          information controlled by Vestry.
        </p>
      </LegalSection>

      <LegalSection title="Background assistance and public content">
        <p>
          Enabled suggested prompts can prepare questions before you send a Chat message, using the
          sources, model, and schedule saved in Settings → Suggested prompts. This can send selected
          financial context, conversation material, and Memory to AI services. Changing these
          choices does not erase requests already received by a provider.
        </p>
        <p>
          Weekly summary and Budget insight automatically send relevant transaction and budget
          information, financial position, recent cash flow, upcoming payments, and language
          preferences to the AI service used for the assessment. They appear in Overview and
          Budgeting without creating a Chat conversation.
        </p>
        <p>
          Web searches send the query to DeepSeek Search; public-page reads send the requested URL
          to DeepSeek Fetch using configured credentials. Retrieval does not use your signed-in
          browser session or its cookies. Retrieved text can become part of AI context, and search
          and fetch usage is recorded separately from model tokens. Help also retrieves public
          release notes from the official changelog and caches them locally; this request does not
          include ledger records or Chat content.
        </p>
      </LegalSection>

      <LegalSection title="Reset local workspace data">
        <p>
          Settings → Data controls → Reset Vestry data clears the signed-in account&apos;s supported
          local workspace data and returns to onboarding while retaining its sign-in identity. This
          is separate from deleting your cloud account. It does not delete external-provider records
          or exported backups, and there is no Undo.
        </p>
      </LegalSection>

      <LegalSection title="Privacy requests">
        <p>
          Follow the steps on the{' '}
          <Link
            className="font-medium text-foreground underline underline-offset-4"
            to="/privacy-request"
          >
            privacy request page
          </Link>
          . Vestry may need to verify that a request comes from the account holder before acting on
          it.
        </p>
      </LegalSection>

      <LegalSection title="Changes to this notice">
        <p>
          Vestry will update this page when its data practices, service providers, or hosting
          regions materially change. The latest revision date appears at the top of the page.
        </p>
      </LegalSection>
    </LegalPageShell>
  )
}

export default PrivacyNoticePage
