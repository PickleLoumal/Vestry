# Vestry Mobile

Native SwiftUI iOS 26 companion for local-first daily bookkeeping.

## Run

1. Open `ios/VestryMobile.xcodeproj` in Xcode 26 or newer.
2. Select the `VestryMobile` scheme and an iOS 26 simulator.
3. Choose a signing team before running on a physical iPhone.

On first launch, create a local ledger from the transaction list or bind a computer from Settings. A local ledger stores accounts, postings and monthly budgets in SwiftData. The account opening balance is the closing balance on the selected ledger date. Budgets use the ledger reporting currency and list excluded foreign currencies. Binding can replace an unused local ledger. Paired accounts use Keychain credentials and the canonical `/transactions` API with stable idempotency keys.

Existing screens support expense, income, transfer, search/filter, editing,
tombstone deletion, background retry, and Face ID locking. The data layer also
supports text/screenshot draft extraction through `TransactionIntakeService`
and the shared `/transactions/parse` endpoint. That service requires a separate
cloud user credential. Its login, screenshot-selection and review UI are not
added by the backend-only sync work; there is no on-device AI fallback.

Computer binding uses a private QR code generated locally beside the pairing JSON by
`python -m vestry.desktop.mobile_access`. In Settings → Bind computer, scan the
computer QR or select its image, review the computer name, then bind. JSON import
and paste remain under Other connection methods. Camera scanning uses Apple's
VisionKit; image decoding uses Core Image and works in Simulator. Both feed the
same validated `ComputerPairing` and `SyncCoordinator.bind` path. The phone pins the computer certificate,
stores the scoped device credential atomically in Keychain, and consumes the
existing desktop API over its opt-in TLS listener. The Electron loopback API
and startup cookie remain separate from device access.

New grants require `--owner-user-id <desktop-ledger-owner-UUID>` along with `--home`,
`--url`, and `--output`. Each phone grant belongs to that account; switching the
desktop login does not change an existing grant's owner. Verify that identity against the desktop Ledger database's `user_profiles` before issuing a QR.

Use `--render-existing path/to/pairing.json` to render an existing device grant
without issuing another one. PNG files have owner-only permissions. The QR contains
the same scoped credential as the JSON; it is private and revocable, not a
short-lived one-time code. Generation currently uses the local pairing CLI, not an
Electron Settings button. Simulator cannot validate physical camera scanning;
use image import there. Camera permission is requested only after tapping Scan.

Reference sync includes the bound user profile and persists its avatar for offline use,
even when the ledger revision is unchanged. It covers ledger identity/settings, account and card metadata,
archived accounts, category hierarchy, canonical and free-form tags, and the
currency catalog. Archived categories remain available for historical references;
renamed accounts and category paths update existing local display labels by ID.
The foreground coordinator checks the existing Ledger revision
every three seconds, with bounded retry backoff. Phone-authored transactions use
the canonical write API, durable exact-request retries, and journal revision
checks. Desktop history is fetched in bounded pages, then subsequent changes
and explicit deletions use an incremental checkpoint. The checkpoint advances
with the final page; pending local edits and original upload requests survive
replay. `resolveConflict(keeping:)` supports explicit conflict choices at the
service layer. Other financial modules keep their existing domain owners.
Background execution is scheduled by iOS and is not continuously realtime.

After the initial pairing, the phone resolves the same Mac automatically using
system Bonjour (`_vestry-ledger._tcp`) when both devices are on a reachable local
network. The Mac app must be running. DHCP and hostname changes do not require
another QR scan. Offline entries stay queued; iCloud and a cloud relay are not
needed for this same-Wi-Fi workflow. Both apps declare local-network permission.

The desktop database needs migration `20261010_0117`. Its sync index contains
only stable transaction identities and existing Ledger revisions. It does not
copy financial values or use an independent revision sequence.

See `docs/architecture/mobile-sync.md` for current-machine binding steps,
ownership boundaries, conflict behavior, and verified/unverified scenarios.
