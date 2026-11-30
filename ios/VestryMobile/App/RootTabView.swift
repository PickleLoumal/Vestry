import LocalAuthentication
import SwiftData
import SwiftUI

enum AppTab: Hashable {
    case chat
    case ledger
    case accounts
    case budgets
}

struct RootTabView: View {
    @Environment(\.modelContext) private var modelContext
    @Environment(\.scenePhase) private var scenePhase
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @AppStorage("vestry.faceIDEnabled") private var faceIDEnabled = false
    @State private var selection: AppTab = .ledger
    @State private var isLocked = false
    @State private var lockMessage: String?
    @ObserveInjection private var inject

    var body: some View {
        TabView(selection: $selection) {
            Tab("聊天", systemImage: "bubble", value: .chat) {
                MobileChatView()
            }
            Tab("流水", systemImage: "list.bullet.rectangle.portrait", value: .ledger) {
                LedgerView()
            }
            Tab("账户", systemImage: "wallet.bifold", value: .accounts) {
                AccountsView()
            }
            Tab("预算", systemImage: "chart.donut", value: .budgets) {
                BudgetsView()
            }
        }
        .tabViewStyle(.sidebarAdaptable)
        .fullScreenCover(isPresented: $isLocked) {
            AppLockView(message: lockMessage, unlock: authenticate)
                .interactiveDismissDisabled()
        }
        .task(id: "\(scenePhase)-\(syncCoordinator.isBound)") {
            if scenePhase == .active, (try? LocalLedgerService.ledger(in: modelContext)?.isIndependent) != true {
                await syncCoordinator.runForegroundSync(context: modelContext)
            }
        }
        .onAppear {
            if faceIDEnabled {
                isLocked = true
                authenticate()
            }
        }
        .onChange(of: faceIDEnabled) { _, enabled in
            if !enabled {
                isLocked = false
                lockMessage = nil
            }
        }
        .onChange(of: scenePhase) { _, phase in
            switch phase {
            case .active:
                if faceIDEnabled && isLocked { authenticate() }
            case .background:
                if faceIDEnabled { isLocked = true }
                if (try? LocalLedgerService.ledger(in: modelContext)?.isIndependent) != true {
                    BackgroundSyncScheduler.schedule()
                }
            default:
                break
            }
        }
        .enableInjection()
    }

    private func authenticate() {
        guard faceIDEnabled, isLocked else { return }
        let context = LAContext()
        var evaluationError: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &evaluationError) else {
            lockMessage = evaluationError?.localizedDescription ?? "此设备暂时无法使用 Face ID。"
            return
        }
        Task { @MainActor in
            do {
                let success = try await context.evaluatePolicy(
                    .deviceOwnerAuthenticationWithBiometrics,
                    localizedReason: "解锁 Vestry 流水"
                )
                if success {
                    lockMessage = nil
                    isLocked = false
                }
            } catch {
                lockMessage = error.localizedDescription
            }
        }
    }
}

private struct AppLockView: View {
    let message: String?
    let unlock: () -> Void

    var body: some View {
        ZStack {
            VestryCanvas()
            VStack(spacing: 22) {
                Image(systemName: "faceid")
                    .font(.system(size: 40, weight: .regular))
                    .foregroundStyle(VestryDesign.accent)
                VStack(spacing: 7) {
                    Text("Vestry 已锁定")
                        .font(.title3.weight(.semibold))
                    Text(message ?? "使用 Face ID 查看你的流水。")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                Button("使用 Face ID 解锁", action: unlock)
                    .buttonStyle(.glassProminent)
                    .tint(VestryDesign.primaryAction)
            }
            .padding(30)
        }
    }
}
