import { Link } from 'react-router-dom'
import { LegalPageShell, LegalSection } from './LegalPageShell'

export function PrivacyRequestPage() {
  return (
    <LegalPageShell
      title="Make a privacy request"
      description="Request access to, correction of, or deletion of information controlled by Vestry."
      updatedAt="24 July 2026"
    >
      <LegalSection title="Submit from Vestry">
        <ol className="list-decimal space-y-3 pl-5">
          <li>Open the Vestry macOS application and sign in.</li>
          <li>
            Go to <strong>Settings → Privacy and diagnostics</strong>.
          </li>
          <li>
            Select <strong>Send feedback</strong>, choose <strong>Other</strong>, and begin the
            message with <strong>Privacy request</strong>.
          </li>
          <li>
            State whether you are requesting access, correction, deletion, or withdrawal of a
            previous permission. Enable contact permission so the Vestry team can reply using the
            email address on your account.
          </li>
        </ol>
        <p>
          Do not put your password, one-time codes, API keys, full account numbers, or identity
          documents in the message.
        </p>
      </LegalSection>

      <LegalSection title="If you cannot access the application">
        <p>
          Reply to the Vestry beta invitation or support conversation through which you received
          access. Include the email address associated with the beta account and write{' '}
          <strong>Privacy request</strong> in the subject or first line. Do not send credentials or
          unnecessary financial information.
        </p>
      </LegalSection>

      <LegalSection title="What happens next">
        <p>
          Vestry will acknowledge the request and may ask for information needed to verify account
          ownership. The team will explain the action taken, the expected timing, or any information
          that must be retained for security or legal reasons.
        </p>
        <p>
          Deleting cloud account information does not remove the local ledger, files, or backups
          stored on your Mac. You control those copies through the application and macOS storage.
        </p>
      </LegalSection>

      <LegalSection title="Learn more">
        <p>
          Read the full{' '}
          <Link className="font-medium text-zinc-950 underline underline-offset-4" to="/privacy">
            Vestry privacy notice
          </Link>{' '}
          for details about local data, service providers, diagnostics, and retention.
        </p>
      </LegalSection>
    </LegalPageShell>
  )
}

export default PrivacyRequestPage
