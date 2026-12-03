#!/usr/bin/env bash
# Compile against Apple's SwiftData runtime and run both data-path harnesses.
set -euo pipefail
cd "$(dirname "$0")/../.."
build=$(mktemp -d)
trap 'rm -rf "$build"' EXIT
sdk=$(xcrun --sdk macosx --show-sdk-path)
mobile=ios/VestryMobile
sources=("$mobile"/Models/*.swift "$mobile"/Core/API/VestryAPIClient.swift
    "$mobile"/Core/Security/KeychainStore.swift "$mobile"/Services/ComputerDiscovery.swift
    "$mobile"/Services/IndependentLedger.swift "$mobile"/Services/ReferenceDataService.swift
    "$mobile"/Services/TransactionSyncService.swift "$mobile"/Services/TransactionIntakeService.swift
    "$mobile"/Services/SyncCoordinator.swift "$mobile"/Features/Capture/CaptureViewModel.swift)
# Seed an actual released store without shipping a second copy of its models.
git show v0.5.30:ios/VestryMobile/Models/LedgerModels.swift > "$build/LedgerModels.swift"
xcrun --sdk macosx swiftc -swift-version 6 -parse-as-library -sdk "$sdk" \
    -module-name VestryMobileFixture -target "$(uname -m)-apple-macosx14.0" \
    "$build/LedgerModels.swift" tests/mobile_released_store_fixture.swift -o "$build/seed"
"$build/seed" "$build/released.store"
for harness in mobile_sync_state mobile_independent_ledger; do
    xcrun --sdk macosx swiftc -swift-version 6 -parse-as-library -sdk "$sdk" \
        -module-name VestryMobileFixture -target "$(uname -m)-apple-macosx14.0" -framework Security \
        "${sources[@]}" "tests/${harness}_harness.swift" -o "$build/$harness"
    "$build/$harness" "$build/released.store"
done
