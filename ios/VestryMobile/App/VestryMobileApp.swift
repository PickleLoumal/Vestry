import SwiftData
import SwiftUI

@main
struct VestryMobileApp: App {
    private let modelContainer: ModelContainer
    @State private var syncCoordinator = SyncCoordinator()

    init() {

        do {
            let schema = Schema([
                CapturedTransaction.self,
                AccountSnapshot.self,
                CategorySnapshot.self,
                TagSnapshot.self,
                LedgerSnapshot.self,
            ])
            modelContainer = try ModelContainer(for: schema)
            try AppBootstrap.seedReferenceDataIfNeeded(context: modelContainer.mainContext)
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
                    await syncCoordinator.synchronize(context: modelContainer.mainContext)
                }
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
