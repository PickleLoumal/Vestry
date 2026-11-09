import SwiftData
import SwiftUI
#if DEBUG
import Darwin
#endif

@main
struct VestryMobileApp: App {
    private let modelContainer: ModelContainer
    @State private var syncCoordinator = SyncCoordinator()

    init() {
        #if DEBUG
        setenv("INJECTION_DIRECTORIES", VestryInjection.sourceDirectory, 1)
        setenv("INJECTION_DERIVED_DATA", VestryInjection.derivedDataDirectory, 1)
        #endif

        do {
            let schema = Schema([
                CapturedTransaction.self,
                AccountSnapshot.self,
                CategorySnapshot.self,
                TagSnapshot.self,
                LedgerSnapshot.self,
                LocalPosting.self,
                MonthlyBudget.self,
            ])
            modelContainer = try ModelContainer(for: schema, configurations: [ModelConfiguration(cloudKitDatabase: .none)])
            try LocalLedgerService.prepare(context: modelContainer.mainContext, hasComputerBinding: VestryCredentials.current != nil)
        } catch {
            fatalError("Unable to initialize Vestry local ledger: \(error)")
        }
    }

    var body: some Scene {
        WindowGroup {
            RootTabView()
                .environment(syncCoordinator)
                .tint(VestryDesign.accent)
        }
        .modelContainer(modelContainer)
        .backgroundTask(.appRefresh(BackgroundSyncScheduler.identifier)) {
            await Task { @MainActor in
                await syncCoordinator.synchronize(context: modelContainer.mainContext)
            }.value
            BackgroundSyncScheduler.schedule()
        }
    }
}
