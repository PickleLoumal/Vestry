import LocalAuthentication
import SwiftData
import SwiftUI

struct ProfileView: View {
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query private var allTransactions: [CapturedTransaction]

    @AppStorage("vestry.faceIDEnabled") private var faceIDEnabled = false
    @State private var showingBinding = false
    @State private var showingUnbindConfirmation = false

    private var pendingCount: Int {
        allTransactions.filter { !$0.isTombstoned && $0.syncState != .posted }.count
    }

    var body: some View {
        NavigationStack {
            ZStack {
                VestryCanvas()
                ScrollView {
                    VStack(alignment: .leading, spacing: 28) {
                        identityCard
                        syncSection
                        securitySection
                        dataSection
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .padding(.bottom, 120)
                }
                .vestryScrollEdgeEffect()
            }
            .navigationTitle("我的")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        showingBinding = true
                    } label: {
                        Image(systemName: "gearshape")
                    }
                    .accessibilityLabel("账户设置")
                }
            }
            .sheet(isPresented: $showingBinding) {
                AccountBindingView()
            }
            .confirmationDialog("解除这台 iPhone 的绑定？", isPresented: $showingUnbindConfirmation) {
                Button("解除绑定", role: .destructive) {
                    try? syncCoordinator.unbind()
                }
                Button("取消", role: .cancel) {}
            } message: {
                Text("本机流水不会被删除；重新绑定同一账户后可以继续同步。")
            }
        }
    }

    private var identityCard: some View {
        HStack(spacing: 16) {
            ZStack {
                RoundedRectangle(cornerRadius: 17)
                    .fill(.black.gradient)
                Text("V")
                    .font(.system(size: 30, weight: .light, design: .serif))
                    .foregroundStyle(.white)
            }
            .frame(width: 62, height: 62)

            VStack(alignment: .leading, spacing: 4) {
                Text("Vestry").font(.title3.weight(.semibold))
                Text(syncCoordinator.accountEmail)
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Image(systemName: syncCoordinator.isBound ? "checkmark.seal.fill" : "person.crop.circle.badge.plus")
                .font(.title2)
                .foregroundStyle(syncCoordinator.isBound ? VestryDesign.success : VestryDesign.cobalt)
        }
        .padding(18)
        .background(.background.opacity(0.78), in: .rect(cornerRadius: 24))
    }

    private var syncSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionEyebrow(text: "同步")
            VStack(spacing: 0) {
                HStack(spacing: 14) {
                    Image(systemName: "macbook")
                        .font(.title2)
                        .frame(width: 44, height: 44)
                        .glassEffect(.regular.tint(syncCoordinator.isBound ? VestryDesign.success.opacity(0.12) : nil), in: .circle)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(syncCoordinator.isBound ? "同账户 Vestry · 已绑定" : "尚未绑定 Vestry")
                            .font(.body.weight(.semibold))
                        Text(lastSyncText)
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    if syncCoordinator.isBound {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(VestryDesign.success)
                    }
                }
                .padding(18)

                Divider().padding(.leading, 76)

                HStack {
                    Label("\(pendingCount) 笔待同步", systemImage: "tray.full")
                    Spacer()
                    Button(syncCoordinator.activity == .syncing ? "同步中…" : "立即同步") {
                        Task { await syncCoordinator.synchronize(context: modelContext) }
                    }
                    .buttonStyle(.glass)
                    .disabled(!syncCoordinator.isBound || syncCoordinator.activity == .syncing)
                }
                .padding(18)
            }
            .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))

            if !syncCoordinator.isBound {
                Button {
                    showingBinding = true
                } label: {
                    Label("绑定 Vestry 账户", systemImage: "person.badge.key.fill")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 52)
                }
                .buttonStyle(.glassProminent)
                .tint(VestryDesign.cobalt)
            }
        }
    }

    private var securitySection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionEyebrow(text: "安全与隐私")
            VStack(spacing: 0) {
                Toggle(isOn: $faceIDEnabled) {
                    Label("使用 Face ID 解锁", systemImage: "faceid")
                }
                .padding(18)
                .onChange(of: faceIDEnabled) { _, enabled in
                    if enabled { verifyBiometrics() }
                }
                Divider().padding(.leading, 54)
                HStack {
                    Label("自动锁定", systemImage: "lock")
                    Spacer()
                    Text("离开应用后").foregroundStyle(.secondary)
                }
                .padding(18)
            }
            .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))
        }
    }

    private var dataSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            SectionEyebrow(text: "数据")
            VStack(alignment: .leading, spacing: 10) {
                Label("本机优先，自动同步", systemImage: "iphone.and.arrow.forward")
                    .font(.body.weight(.semibold))
                Text("流水先安全存入本机，再与同账户 Vestry 自动同步。AI 不可用或电脑离线，都不会阻止记账。")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
                    .fixedSize(horizontal: false, vertical: true)
                if syncCoordinator.isBound {
                    Button("解除此设备绑定", role: .destructive) {
                        showingUnbindConfirmation = true
                    }
                    .padding(.top, 8)
                }
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .padding(18)
            .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))
        }
    }

    private var lastSyncText: String {
        if let date = syncCoordinator.lastSuccessfulSync {
            return "上次同步 \(date.formatted(.relative(presentation: .named)))"
        }
        return syncCoordinator.isBound ? "等待首次自动同步" : "绑定一次后自动保持同步"
    }

    private func verifyBiometrics() {
        let context = LAContext()
        var error: NSError?
        guard context.canEvaluatePolicy(.deviceOwnerAuthenticationWithBiometrics, error: &error) else {
            faceIDEnabled = false
            return
        }
        Task {
            let success = (try? await context.evaluatePolicy(
                .deviceOwnerAuthenticationWithBiometrics,
                localizedReason: "使用 Face ID 保护 Vestry 流水"
            )) ?? false
            if !success { faceIDEnabled = false }
        }
    }
}

private struct AccountBindingView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator

    @State private var email = ""
    @State private var serverURL = ""
    @State private var accessToken = ""
    @State private var errorMessage: String?
    @State private var isBinding = false

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("Vestry 账户邮箱", text: $email)
                        .keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never)
                    TextField("Vestry 服务地址", text: $serverURL)
                        .keyboardType(.URL)
                        .textInputAutocapitalization(.never)
                    SecureField("账户访问令牌", text: $accessToken)
                } header: {
                    Text("首次绑定")
                } footer: {
                    Text("绑定信息会写入此 iPhone 的 Keychain。以后无需扫码或逐笔批准。")
                }

                if let errorMessage {
                    Section { Text(errorMessage).foregroundStyle(.red) }
                }
            }
            .navigationTitle("绑定 Vestry")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isBinding ? "验证中…" : "绑定") {
                        Task { await bind() }
                    }
                    .disabled(email.isEmpty || serverURL.isEmpty || accessToken.isEmpty || isBinding)
                }
            }
        }
        .presentationDetents([.medium, .large])
    }

    @MainActor
    private func bind() async {
        guard let url = URL(string: serverURL), url.scheme == "https" || url.host == "localhost" else {
            errorMessage = "请输入 HTTPS Vestry 服务地址。"
            return
        }
        isBinding = true
        defer { isBinding = false }
        do {
            try await syncCoordinator.bind(baseURL: url, accessToken: accessToken, email: email)
            await syncCoordinator.synchronize(context: modelContext)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}
