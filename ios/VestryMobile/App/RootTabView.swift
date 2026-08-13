import LocalAuthentication
import SwiftUI

enum AppTab: Hashable {
    case capture
    case ledger
    case profile
}

struct RootTabView: View {
    @Environment(\.modelContext) private var modelContext
    @Environment(\.scenePhase) private var scenePhase
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @AppStorage("vestry.faceIDEnabled") private var faceIDEnabled = false
    @State private var selection: AppTab = .capture
    @State private var isLocked = false
    @State private var lockMessage: String?

    var body: some View {
        TabView(selection: $selection) {
            Tab("记一笔", systemImage: "square.and.pencil", value: .capture) {
                CaptureView {
                    selection = .ledger
                }
            }

            Tab("流水", systemImage: "list.bullet.rectangle.portrait", value: .ledger) {
                LedgerView()
            }

            Tab("我的", systemImage: "person.crop.circle", value: .profile) {
                ProfileView()
            }
        }
        .tabViewBottomAccessory {
            LocalFirstAccessory()
        }
        .fullScreenCover(isPresented: $isLocked) {
            AppLockView(message: lockMessage, unlock: authenticate)
                .interactiveDismissDisabled()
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
                Task { await syncCoordinator.synchronize(context: modelContext) }
            case .background:
                if faceIDEnabled { isLocked = true }
                BackgroundSyncScheduler.schedule()
            default:
                break
            }
        }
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
                    .font(.system(size: 54, weight: .light))
                    .foregroundStyle(VestryDesign.cobalt)
                VStack(spacing: 7) {
                    Text("Vestry 已锁定")
                        .font(.title2.weight(.semibold))
                    Text(message ?? "使用 Face ID 查看你的流水。")
                        .font(.subheadline)
                        .foregroundStyle(.secondary)
                        .multilineTextAlignment(.center)
                }
                Button("使用 Face ID 解锁", action: unlock)
                    .buttonStyle(.glassProminent)
                    .tint(VestryDesign.cobalt)
            }
            .padding(30)
        }
    }
}

private struct LocalFirstAccessory: View {
    @Environment(SyncCoordinator.self) private var syncCoordinator

    var body: some View {
        Group {
            switch syncCoordinator.activity {
            case .syncing:
                Label("正在与 Vestry 同步", systemImage: "arrow.trianglehead.2.clockwise.rotate.90")
            case .failed:
                Label("同步将在稍后重试", systemImage: "exclamationmark.arrow.trianglehead.2.clockwise.rotate.90")
            case .blocked:
                Label("流水会先安全保存在此 iPhone", systemImage: "iphone")
            case .idle:
                EmptyView()
            }
        }
        .font(.caption.weight(.medium))
        .foregroundStyle(.secondary)
    }
}
