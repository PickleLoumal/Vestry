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
            modelContainer = try ModelContainer(for: IndependentLedger.schema)
        } catch {
            fatalError("Unable to initialize Vestry local ledger: \(error)")
        }
    }

    var body: some Scene {
        WindowGroup {
            RootTabView()
                .environment(syncCoordinator)
                .tint(VestryDesign.accent)
                .task {
                    guard syncCoordinator.isBound else { return }
                    await syncCoordinator.synchronize(context: modelContainer.mainContext)
                }
        }
        .modelContainer(modelContainer)
        .backgroundTask(.appRefresh(BackgroundSyncScheduler.identifier)) {
            await Task { @MainActor in
                guard syncCoordinator.isBound else { return }
                await syncCoordinator.synchronize(context: modelContainer.mainContext)
                BackgroundSyncScheduler.schedule()
            }.value
        }
    }
}
