#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/../.."
test_work=$(mktemp -d /private/tmp/vestry-mobile-core.XXXXXX)
trap 'rm -rf "$test_work"' EXIT
sources=(
  ios/VestryMobile/Models/*.swift
  ios/VestryMobile/Core/API/VestryAPIClient.swift
  ios/VestryMobile/Core/Security/KeychainStore.swift
  ios/VestryMobile/Features/Capture/CaptureViewModel.swift
  ios/VestryMobile/Services/LocalLedgerService.swift
  ios/VestryMobile/Services/ReferenceDataService.swift
  ios/VestryMobile/Services/TransactionSyncService.swift
  ios/VestryMobile/Services/TransactionIntakeService.swift
  ios/VestryMobile/Services/SyncCoordinator.swift
  ios/VestryMobile/Services/ComputerDiscovery.swift
)
sdk_path=$(xcrun --sdk macosx --show-sdk-path)
xcrun swiftc -swift-version 6 -parse-as-library -sdk "$sdk_path" -module-cache-path "$test_work/cache" \
  "${sources[@]}" tests/mobile_independent_harness.swift -o "$test_work/independent"
"$test_work/independent"
xcrun swiftc -swift-version 6 -parse-as-library -sdk "$sdk_path" -module-cache-path "$test_work/cache" \
  "${sources[@]}" tests/mobile_sync_state_harness.swift -o "$test_work/legacy-sync"
"$test_work/legacy-sync"
