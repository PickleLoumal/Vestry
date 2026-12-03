import LocalAuthentication
import PhotosUI
import SwiftData
import SwiftUI
import UniformTypeIdentifiers

struct ProfileView: View {
    @ObserveInjection private var inject
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query private var allTransactions: [CapturedTransaction]
    @Query private var ledgers: [LedgerSnapshot]

    @AppStorage("vestry.faceIDEnabled") private var faceIDEnabled = false
    @State private var showingBinding = false
    @State private var showingCreation = false
    @Environment(\.dismiss) private var dismiss

    private var ledger: LedgerSnapshot? { ledgers.first }
    private var profile: UserProfileSnapshot? { ledger?.userProfile }
    private var displayName: String { profile?.name ?? ledger?.name ?? "Vestry" }

    private var pendingCount: Int {
        allTransactions.filter { !$0.isTombstoned && $0.syncState != .posted }.count
    }

    var body: some View {
        NavigationStack {
            ZStack {
                VestryCanvas()
                VStack(spacing: 0) {
                    profileHeader

                    ScrollView {
                        VStack(alignment: .leading, spacing: 28) {
                            identityCard
                            if ledger == nil && !syncCoordinator.isBound {
                                Button("创建本机账本") { showingCreation = true }
                                    .buttonStyle(.borderedProminent)
                            }
                            syncSection
                            securitySection
                        }
                        .padding(.horizontal, 20)
                        .padding(.top, 8)
                        .padding(.bottom, 120)
                    }
                    .vestryScrollEdgeEffect()
                }
            }
            .toolbar(.hidden, for: .navigationBar)
        }
        .sheet(isPresented: $showingCreation) { CreateIndependentLedgerView() }
        .sheet(isPresented: $showingBinding) {
            AccountBindingView()
        }
        .enableInjection()
    }

    private var profileHeader: some View {
        VestryPageHeader("设置") {
            Button("完成") { dismiss() }
        }
    }

    private var identityCard: some View {
        HStack(spacing: 16) {
            ZStack {
                RoundedRectangle(cornerRadius: 17)
                    .fill(.black.gradient)
                if let ledger, ledger.avatarImageURL == profile?.avatarURL,
                   let data = ledger.avatarImageData, let avatar = UIImage(data: data) {
                    Image(uiImage: avatar)
                        .resizable()
                        .scaledToFill()
                } else {
                    Text(String(displayName.prefix(1)).uppercased())
                        .font(.system(size: 24, weight: .regular, design: .serif))
                        .foregroundStyle(.white)
                }
            }
            .frame(width: 52, height: 52)
            .clipShape(.rect(cornerRadius: 17))

            VStack(alignment: .leading, spacing: 4) {
                Text(displayName).font(.headline)
                Text(ledger?.isIndependent == true ? "本机独立账本" : (profile?.username ?? syncCoordinator.accountEmail))
                    .font(.footnote)
                    .foregroundStyle(.secondary)
            }
            Spacer()
            Image(systemName: syncCoordinator.isBound ? "checkmark.seal.fill" : "person.crop.circle.badge.plus")
                .font(.body)
                .foregroundStyle(syncCoordinator.isBound ? VestryDesign.success : VestryDesign.accent)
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
                        .font(.body)
                        .frame(width: 38, height: 38)
                        .glassEffect(.regular.tint(syncCoordinator.isBound ? VestryDesign.success.opacity(0.12) : nil), in: .circle)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(syncCoordinator.isBound ? "电脑 · 已绑定" : "尚未绑定电脑")
                            .font(.subheadline.weight(.semibold))
                        Text(lastSyncText)
                            .font(.caption2)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    if syncCoordinator.isBound {
                        Image(systemName: "checkmark.circle.fill")
                            .foregroundStyle(VestryDesign.success)
                    }
                }
                .padding(18)

                if syncCoordinator.isBound {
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
                    .font(.subheadline)
                    .padding(18)
                }
            }
            .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))

            Group {
                Button {
                    showingBinding = true
                } label: {
                    Label(syncCoordinator.isBound ? "更新电脑绑定" : "绑定电脑", systemImage: "person.badge.key.fill")
                        .font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 52)
                }
                .buttonStyle(.glassProminent)
                .tint(.blue)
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
                .font(.subheadline)
                .padding(18)
            }
            .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))
        }
    }

    private var lastSyncText: String {
        if ledger?.isIndependent == true { return "此账本保存在本机" }
        if case let .failed(message) = syncCoordinator.activity { return message }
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

    @State private var pairingText = ""
    @State private var importingPairing = false
    @State private var errorMessage: String?
    @State private var isBinding = false
    @State private var showingScanner = false
    @State private var selectedQRImage: PhotosPickerItem?
    @State private var isReadingImage = false

    private var scannedComputer: ComputerPairing? { try? ComputerPairing.decode(pairingText) }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    Button { showingScanner = true } label: {
                        Label("扫码绑定电脑", systemImage: "qrcode.viewfinder")
                    }
                    PhotosPicker(selection: $selectedQRImage, matching: .images) {
                        Label("从二维码图片识别", systemImage: "photo")
                    }
                    if isReadingImage { ProgressView("正在识别…") }
                    if let computer = scannedComputer {
                        LabeledContent("电脑", value: computer.computerName)
                        LabeledContent("地址", value: computer.baseURL.host ?? "")
                    }
                } header: {
                    Text("首次绑定")
                } footer: {
                    Text("扫描电脑生成的 Vestry 绑定二维码，确认电脑后点「绑定」。手机与电脑在同一网络且电脑在线时自动同步。")
                }
                .disabled(isBinding || isReadingImage)

                Section {
                    DisclosureGroup("其他连接方式") {
                        Button("从电脑连接文件导入") { importingPairing = true }
                        SecureField("粘贴电脑生成的连接信息", text: $pairingText)
                            .textInputAutocapitalization(.never)
                            .autocorrectionDisabled()
                    }
                }
                .disabled(isBinding || isReadingImage)

                if let errorMessage {
                    Section { Text(errorMessage).foregroundStyle(.red) }
                }
            }
            .navigationTitle("绑定 Vestry")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }.disabled(isBinding)
                }
                ToolbarItem(placement: .confirmationAction) {
                    Button(isBinding ? "验证中…" : "绑定") {
                        Task { await bind() }
                    }
                    .disabled(scannedComputer == nil || isBinding || isReadingImage)
                }
            }
        }
        .fileImporter(isPresented: $importingPairing, allowedContentTypes: [.json]) { result in
            do {
                let url = try result.get()
                let access = url.startAccessingSecurityScopedResource()
                defer { if access { url.stopAccessingSecurityScopedResource() } }
                acceptPairing(try String(contentsOf: url, encoding: .utf8))
            } catch { errorMessage = error.localizedDescription }
        }
        .sheet(isPresented: $showingScanner) {
            PairingQRScanner(onScan: acceptPairing)
        }
        .task(id: selectedQRImage) {
            guard let selectedQRImage else { return }
            isReadingImage = true
            defer { isReadingImage = false }
            do {
                guard let data = try await selectedQRImage.loadTransferable(type: Data.self) else {
                    throw PairingQRImage.ImageError.noUniquePairing
                }
                let text = try await Task.detached(priority: .userInitiated) {
                    try PairingQRImage.decode(data)
                }.value
                guard !Task.isCancelled else { return }
                acceptPairing(text)
            } catch {
                guard !Task.isCancelled else { return }
                errorMessage = error.localizedDescription
            }
        }
        .interactiveDismissDisabled(isBinding)
        .presentationDetents([.medium, .large])
    }

    private func acceptPairing(_ text: String) {
        do {
            _ = try ComputerPairing.decode(text)
            pairingText = text
            errorMessage = nil
        } catch {
            pairingText = ""
            errorMessage = error.localizedDescription
        }
    }

    @MainActor
    private func bind() async {
        guard !isBinding else { return }
        errorMessage = nil
        isBinding = true
        defer { isBinding = false }
        do {
            try await syncCoordinator.bind(pairingText: pairingText, context: modelContext)
            await syncCoordinator.synchronize(context: modelContext)
            dismiss()
        } catch {
            errorMessage = error.localizedDescription
        }
    }
}

struct LedgerSettingsButton: View {
    @State private var showingSettings = false

    var body: some View {
        Button {
            showingSettings = true
        } label: {
            Label("设置", systemImage: "gearshape")
        }
        .labelStyle(.iconOnly)
        .sheet(isPresented: $showingSettings) { ProfileView() }
    }
}

struct CreateIndependentLedgerView: View {
    @Environment(\.modelContext) private var context
    @Environment(\.dismiss) private var dismiss
    @State private var name = "我的账本"
    @State private var currency = "HKD"
    @State private var timezone = TimeZone.current.identifier
    @State private var errorMessage: String?

    var body: some View {
        NavigationStack {
            Form {
                TextField("账本名称", text: $name)
                Picker("记账币种", selection: $currency) {
                    ForEach(IndependentLedger.currencies, id: \.self) { Text($0) }
                }
                Picker("账本时区", selection: $timezone) {
                    ForEach(Array(Set(TimeZone.knownTimeZoneIdentifiers + [timezone])).sorted(), id: \.self) { Text($0) }
                }
                if let errorMessage { Text(errorMessage).foregroundStyle(.red) }
            }
            .navigationTitle("创建本机账本")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("创建") {
                        do {
                            try IndependentLedger.create(name: name, currency: currency, timezone: timezone, context: context)
                            dismiss()
                        } catch { errorMessage = error.localizedDescription }
                    }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }
}
