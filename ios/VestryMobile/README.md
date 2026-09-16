# Vestry Mobile

Native SwiftUI iOS 26 companion for local-first daily bookkeeping.

## Run

1. Open `ios/VestryMobile.xcodeproj` in Xcode 26 or newer.
2. Select the `VestryMobile` scheme and an iOS 26 simulator.
3. Choose a signing team before running on a physical iPhone.

The Debug build seeds local account/category snapshots and sample transactions so the complete interface is visible immediately. Transactions are persisted with SwiftData. Account credentials are stored in Keychain and writes reuse Vestry's canonical `/transactions` API with stable idempotency keys.

Implemented flows include expense, income, transfer, AI/default analysis with an on-device fallback, receipt and note storage, search/filter, full ledger-field editing, tombstone deletion, background retry, and Face ID app locking.

Computer binding uses a private QR code generated locally beside the pairing JSON by
`python -m vestry.desktop.mobile_access`. In Profile → Bind computer, scan the
computer QR or select its image, review the computer name, then bind. JSON import
and paste remain under Other connection methods. Camera scanning uses Apple's
VisionKit; image decoding uses Core Image and works in Simulator. Both feed the
same validated `ComputerPairing` and `SyncCoordinator.bind` path. The phone pins the computer certificate,
stores the scoped device credential atomically in Keychain, and consumes the
existing desktop API over its opt-in TLS listener. The Electron loopback API
and startup cookie remain separate from device access.

New grants require `--owner-user-id <Supabase-user-UUID>` along with `--home`,
`--url`, and `--output`. Each phone grant belongs to that account; switching the
desktop login does not change an existing grant's owner.

Use `--render-existing path/to/pairing.json` to render an existing device grant
without issuing another one. PNG files have owner-only permissions. The QR contains
the same scoped credential as the JSON; it is private and revocable, not a
short-lived one-time code. Generation currently uses the local pairing CLI, not an
Electron Settings button. Simulator cannot validate physical camera scanning;
use image import there. Camera permission is requested only after tapping Scan.

Reference sync covers the ledger identity/settings, account and card metadata,
archived accounts, category hierarchy, canonical and free-form tags, and the
currency catalog. The foreground coordinator checks the existing Ledger revision
every three seconds, with bounded retry backoff. Phone-authored transactions use
the canonical write API, durable exact-request retries, and journal revision
checks. Desktop transaction history and other financial modules are not mirrored.
Background execution is scheduled by iOS and is not continuously realtime.

See `docs/architecture/mobile-sync.md` for current-machine binding steps,
ownership boundaries, conflict behavior, and verified/unverified scenarios.
