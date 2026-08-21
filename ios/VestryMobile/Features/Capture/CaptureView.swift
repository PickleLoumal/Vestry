import PhotosUI
import SwiftData
import SwiftUI

struct CaptureView: View {
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(sort: \AccountSnapshot.sortOrder) private var accounts: [AccountSnapshot]
    @Query(sort: \CategorySnapshot.sortOrder) private var categories: [CategorySnapshot]
    @Query(sort: \CapturedTransaction.createdAt, order: .reverse) private var recentTransactions: [CapturedTransaction]

    @State private var viewModel = CaptureViewModel()
    @State private var selectedPhoto: PhotosPickerItem?
    @State private var showingSavedConfirmation = false
    @FocusState private var focusedField: Field?

    let onSaved: () -> Void

    enum Field { case amount, description, note }

    private var selectedAccount: AccountSnapshot? {
        accounts.first { $0.id == viewModel.draft.sourceAccountID }
    }

    private var selectedCategory: CategorySnapshot? {
        categories.first { $0.id == viewModel.draft.categoryID }
    }

    private var selectedDestinationAccount: AccountSnapshot? {
        accounts.first { $0.id == viewModel.draft.destinationAccountID }
    }

    private var eligibleCategories: [CategorySnapshot] {
        categories.filter { $0.isLeaf && $0.kind == viewModel.draft.kind }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                VestryCanvas()
                ScrollView {
                    VStack(alignment: .leading, spacing: 28) {
                        kindPicker
                        amountEditor
                        attributeControls
                        if viewModel.isAnalyzing || viewModel.analysis != nil {
                            analysisPanel
                                .transition(.opacity.combined(with: .move(edge: .top)))
                        }
                        receiptSection
                        noteSection
                    }
                    .padding(.horizontal, 20)
                    .padding(.top, 8)
                    .padding(.bottom, 150)
                }
                .scrollDismissesKeyboard(.interactively)
                .vestryScrollEdgeEffect()
            }
            .navigationTitle("记一笔")
            .navigationBarTitleDisplayMode(.large)
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Button {
                        focusedField = focusedField == nil ? .amount : nil
                    } label: {
                        Image(systemName: "sparkles")
                    }
                    .accessibilityLabel("聚焦记账")
                }
            }
            .safeAreaInset(edge: .bottom) {
                saveAction
            }
            .task {
                viewModel.prepare(accounts: accounts)
                focusedField = .amount
            }
            .onChange(of: viewModel.draft.amountText) { _, _ in scheduleAnalysis() }
            .onChange(of: viewModel.draft.descriptionText) { _, _ in scheduleAnalysis() }
            .onChange(of: selectedPhoto) { _, item in
                guard let item else { return }
                Task { await loadReceipt(item) }
            }
            .sensoryFeedback(.success, trigger: showingSavedConfirmation)
            .alert("已保存到此 iPhone", isPresented: $showingSavedConfirmation) {
                Button("查看流水", action: onSaved)
                Button("继续记账", role: .cancel) { focusedField = .amount }
            } message: {
                Text(syncCoordinator.isBound ? "电脑可用时会自动录入同一 Vestry 账户。" : "绑定 Vestry 账户前，流水会安全保存在本机。")
            }
        }
    }

    private var kindPicker: some View {
        GlassEffectContainer(spacing: 8) {
            HStack(spacing: 8) {
                ForEach(TransactionKind.allCases) { kind in
                    Button {
                        withAnimation(.smooth(duration: 0.28)) {
                            viewModel.selectKind(kind, accounts: accounts)
                        }
                        scheduleAnalysis()
                    } label: {
                        Label(kind.title, systemImage: kind.symbol)
                            .font(.subheadline.weight(.semibold))
                            .frame(maxWidth: .infinity, minHeight: 48)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(viewModel.draft.kind == kind ? .white : .primary)
                    .glassEffect(
                        .regular
                            .tint(viewModel.draft.kind == kind ? VestryDesign.cobalt : nil)
                            .interactive(),
                        in: .capsule
                    )
                    .accessibilityAddTraits(viewModel.draft.kind == kind ? .isSelected : [])
                }
            }
        }
    }

    private var amountEditor: some View {
        VStack(alignment: .leading, spacing: 14) {
            SectionEyebrow(text: "金额")
            HStack(alignment: .firstTextBaseline, spacing: 7) {
                Text(currencySymbol(viewModel.draft.currencyCode))
                    .font(.system(size: 30, weight: .medium, design: .rounded))
                    .foregroundStyle(.secondary)
                TextField("0.00", text: $viewModel.draft.amountText)
                    .font(.system(size: 58, weight: .medium, design: .rounded))
                    .tracking(-2.4)
                    .keyboardType(.decimalPad)
                    .focused($focusedField, equals: .amount)
                    .minimumScaleFactor(0.55)
                    .lineLimit(1)
                    .accessibilityLabel("金额")
            }

            TextField(descriptionPrompt, text: $viewModel.draft.descriptionText)
                .font(.title2.weight(.medium))
                .textInputAutocapitalization(.sentences)
                .submitLabel(.done)
                .focused($focusedField, equals: .description)
                .padding(.vertical, 8)
                .overlay(alignment: .bottom) {
                    Rectangle().fill(.separator).frame(height: 0.5)
                }
        }
    }

    private var attributeControls: some View {
        GlassEffectContainer(spacing: 18) {
            ScrollView(.horizontal) {
                HStack(spacing: 10) {
                    Menu {
                        ForEach(accounts.filter { !$0.isArchived }) { account in
                            Button {
                                viewModel.selectAccount(account)
                                scheduleAnalysis()
                            } label: {
                                Label(account.displayName, systemImage: account.symbolName)
                            }
                        }
                    } label: {
                        Label(selectedAccount?.displayName ?? "选择账户", systemImage: selectedAccount?.symbolName ?? "wallet.bifold")
                            .font(.subheadline.weight(.medium))
                            .padding(.horizontal, 13)
                            .frame(minHeight: 44)
                    }
                    .glassEffect(.regular.interactive(), in: .capsule)

                    if viewModel.draft.kind == .transfer {
                        Menu {
                            ForEach(accounts.filter { !$0.isArchived && $0.id != viewModel.draft.sourceAccountID }) { account in
                                Button {
                                    viewModel.draft.destinationAccountID = account.id
                                } label: {
                                    Label(account.displayName, systemImage: account.symbolName)
                                }
                            }
                        } label: {
                            Label(
                                selectedDestinationAccount?.displayName ?? "选择转入账户",
                                systemImage: "arrow.down.to.line.compact"
                            )
                            .font(.subheadline.weight(.medium))
                            .padding(.horizontal, 13)
                            .frame(minHeight: 44)
                        }
                        .glassEffect(.regular.interactive(), in: .capsule)
                    } else {
                        Menu {
                            Button("暂不分类") { viewModel.draft.categoryID = nil }
                            ForEach(eligibleCategories) { category in
                                Button {
                                    viewModel.draft.categoryID = category.id
                                } label: {
                                    Label(category.fullPath, systemImage: category.symbolName)
                                }
                            }
                        } label: {
                            Label(selectedCategory?.name ?? viewModel.analysis?.suggestedCategoryPath ?? "选择分类", systemImage: selectedCategory?.symbolName ?? "square.grid.2x2")
                                .font(.subheadline.weight(.medium))
                                .padding(.horizontal, 13)
                                .frame(minHeight: 44)
                        }
                        .glassEffect(.regular.interactive(), in: .capsule)

                        Menu {
                            Button("无标签") { viewModel.draft.businessTag = nil }
                            ForEach(BusinessTag.allCases) { tag in
                                Button {
                                    viewModel.draft.businessTag = tag.rawValue
                                } label: {
                                    Label(tag.title, systemImage: tag.symbol)
                                }
                            }
                        } label: {
                            let tag = viewModel.draft.businessTag.flatMap(BusinessTag.init(rawValue:))
                            Label(tag?.title ?? "支出标签", systemImage: tag?.symbol ?? "briefcase")
                                .font(.subheadline.weight(.medium))
                                .padding(.horizontal, 13)
                                .frame(minHeight: 44)
                        }
                        .glassEffect(.regular.interactive(), in: .capsule)
                    }

                    DatePicker(
                        "日期",
                        selection: $viewModel.draft.transactionDate,
                        displayedComponents: .date
                    )
                    .labelsHidden()
                    .padding(.horizontal, 12)
                    .frame(minHeight: 44)
                    .glassEffect(.regular.interactive(), in: .capsule)
                }
                .padding(.vertical, 4)
            }
            .scrollIndicators(.hidden)
        }
    }

    @ViewBuilder
    private var analysisPanel: some View {
        VStack(alignment: .leading, spacing: 18) {
            HStack {
                Label(viewModel.analysis?.source.title ?? "AI 正在分析", systemImage: "sparkles")
                    .font(.headline)
                Spacer()
                if let confidence = viewModel.analysis?.confidence {
                    Text("置信度 \(confidence, format: .percent.precision(.fractionLength(0)))")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(VestryDesign.cobalt)
                } else {
                    ProgressView().controlSize(.small)
                }
            }

            if let analysis = viewModel.analysis {
                AnalysisRow(label: "商户", value: analysis.merchant, systemImage: "storefront")
                AnalysisRow(label: "分类（叶子）", value: analysis.suggestedCategoryPath ?? "等待选择", systemImage: "tag")
                AnalysisRow(label: "Business Tag", value: analysis.suggestedTag ?? "无", systemImage: "briefcase")
                HStack {
                    Label("重复检查", systemImage: "checkmark.shield")
                    Spacer()
                    Text(analysis.duplicateRisk ? "发现疑似重复" : "未发现重复")
                        .foregroundStyle(analysis.duplicateRisk ? .orange : VestryDesign.success)
                }
                .font(.subheadline)

                Text(analysis.summary)
                    .font(.caption)
                    .foregroundStyle(.secondary)

                if analysis.suggestedCategoryID != nil || analysis.suggestedTag != nil {
                    Button("采用 AI 建议") { viewModel.acceptAnalysis() }
                        .buttonStyle(.glass)
                }
            }
        }
        .padding(18)
        .background(.background.opacity(0.78), in: .rect(cornerRadius: 24))
        .overlay {
            RoundedRectangle(cornerRadius: 24)
                .stroke(.white.opacity(0.72), lineWidth: 0.75)
        }
    }

    private var receiptSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                SectionEyebrow(text: "收据")
                Spacer()
                PhotosPicker(selection: $selectedPhoto, matching: .images) {
                    Label(viewModel.draft.receiptImageData == nil ? "添加" : "更换", systemImage: "camera")
                }
                .buttonStyle(.glass)
            }

            if let data = viewModel.draft.receiptImageData {
                HStack(spacing: 14) {
                    ReceiptThumbnail(data: data)
                    VStack(alignment: .leading, spacing: 4) {
                        Text(viewModel.draft.receiptFilename ?? "收据图片")
                            .font(.subheadline.weight(.semibold))
                        Text("已安全保存到本机流水")
                            .font(.caption)
                            .foregroundStyle(.secondary)
                    }
                    Spacer()
                    Button(role: .destructive) {
                        viewModel.draft.receiptImageData = nil
                        viewModel.draft.receiptFilename = nil
                        selectedPhoto = nil
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .buttonStyle(.glass)
                }
            }
        }
    }

    private var noteSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionEyebrow(text: "备注")
            TextField("补充说明（可选）", text: $viewModel.draft.note, axis: .vertical)
                .lineLimit(2 ... 5)
                .focused($focusedField, equals: .note)
                .padding(16)
                .background(.background.opacity(0.7), in: .rect(cornerRadius: 18))
        }
    }

    private var saveAction: some View {
        VStack(spacing: 8) {
            Button {
                save()
            } label: {
                Label("保存流水", systemImage: "square.and.arrow.down")
                    .font(.headline)
                    .frame(maxWidth: .infinity, minHeight: 54)
            }
            .buttonStyle(.glassProminent)
            .tint(VestryDesign.cobalt)
            .disabled(!viewModel.draft.isValid)

            Label("先保存到此 iPhone", systemImage: "iphone")
                .font(.caption)
                .foregroundStyle(.secondary)
            if let errorMessage = viewModel.errorMessage {
                Text(errorMessage)
                    .font(.caption)
                    .foregroundStyle(.red)
            }
        }
        .padding(.horizontal, 20)
        .padding(.top, 10)
        .padding(.bottom, 4)
    }

    private func scheduleAnalysis() {
        viewModel.scheduleAnalysis(
            accounts: accounts,
            categories: categories,
            recent: recentTransactions
        )
    }

    private func save() {
        do {
            _ = try viewModel.save(context: modelContext, accounts: accounts, categories: categories)
            showingSavedConfirmation = true
            focusedField = nil
            Task { await syncCoordinator.synchronize(context: modelContext) }
        } catch {
            viewModel.errorMessage = error.localizedDescription
        }
    }

    private func loadReceipt(_ item: PhotosPickerItem) async {
        guard let data = try? await item.loadTransferable(type: Data.self) else { return }
        await MainActor.run {
            viewModel.draft.receiptImageData = data
            viewModel.draft.receiptFilename = "receipt-\(Date.now.formatted(.iso8601.year().month().day())).jpg"
        }
    }

    private func currencySymbol(_ code: String) -> String {
        switch code {
        case "HKD": "HK$"
        case "USD": "US$"
        case "CNY": "CN¥"
        default: code
        }
    }

    private var descriptionPrompt: String {
        switch viewModel.draft.kind {
        case .expense: "这笔钱花在了哪里？"
        case .income: "这笔收入来自哪里？"
        case .transfer: "这笔转账是做什么？"
        }
    }
}

private struct AnalysisRow: View {
    let label: String
    let value: String
    let systemImage: String

    var body: some View {
        HStack(spacing: 12) {
            Image(systemName: systemImage)
                .frame(width: 22)
                .foregroundStyle(.secondary)
            Text(label).foregroundStyle(.secondary)
            Spacer()
            Text(value)
                .fontWeight(.medium)
                .multilineTextAlignment(.trailing)
        }
        .font(.subheadline)
    }
}
