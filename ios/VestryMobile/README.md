# Vestry Mobile

Native SwiftUI iOS 26 companion for local-first daily bookkeeping.

## Run

1. Open `ios/VestryMobile.xcodeproj` in Xcode 26 or newer.
2. Select the `VestryMobile` scheme and an iOS 26 simulator.
3. Choose a signing team before running on a physical iPhone.

The Debug build seeds local account/category snapshots and sample transactions so the complete interface is visible immediately. Transactions are persisted with SwiftData. Account credentials are stored in Keychain and writes reuse Vestry's canonical `/transactions` API with stable idempotency keys.

Implemented flows include expense, income, transfer, AI/default analysis with an on-device fallback, receipt and note storage, search/filter, full ledger-field editing, tombstone deletion, background retry, and Face ID app locking.

The current engineering binding bridge accepts a Vestry service URL and bearer token, validates them against the account API, then keeps them in Keychain so routine sync needs no QR code or per-item approval. A production App Store login still needs hosted Supabase sign-in/refresh-token handling or a server-side mobile-device registration endpoint; local persistence and the idempotent sync queue are already independent of that UI boundary.
