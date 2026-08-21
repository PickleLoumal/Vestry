import PhotosUI
import SwiftData
import SwiftUI

struct TransactionEditorView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(sort: \AccountSnapshot.sortOrder) private var accounts: [AccountSnapshot]
    @Query(sort: \CategorySnapshot.sortOrder) private var categories: [CategorySnapshot]

    let transaction: CapturedTransaction

    @State private var kind: TransactionKind
    @State private var amountText: String
    @State private var descriptionText: String
    @State private var date: Date
    @State private var accountID: String?
    @State private var destinationAccountID: String?
    @State private var categoryID: String?
    @State private var businessTag: String
    @State private var note: String
    @State private var receiptImageData: Data?
    @State private var receiptFilename: String?
    @State private var selectedPhoto: PhotosPickerItem?
    @State private var showingDeleteConfirmation = false
    @State private var errorMessage: String?

    init(transaction: CapturedTransaction) {
        self.transaction = transaction
        _kind = State(initialValue: transaction.kind)
        _amountText = State(initialValue: MoneyInput.text(from: transaction.amountMinorUnits))
        _descriptionText = State(initialValue: transaction.descriptionText)
        _date = State(initialValue: transaction.transactionDate)
        _accountID = State(initialValue: transaction.sourceAccountID)
        _destinationAccountID = State(initialValue: transaction.destinationAccountID)
        _categoryID = State(initialValue: transaction.categoryID)
        _businessTag = State(initialValue: transaction.businessTag ?? "")
        _note = State(initialValue: transaction.note)
        _receiptImageData = State(initialValue: transaction.receiptImageData)
        _receiptFilename = State(initialValue: transaction.receiptFilename)
    }

    private var eligibleCategories: [CategorySnapshot] {
        categories.filter { $0.isLeaf && $0.kind == kind }
    }

    var body: some View {
        ZStack {
            VestryCanvas()
            ScrollView {
                VStack(spacing: 24) {
                    editorHeader
                    kindPicker
                    amountSection
                    detailsSection
                    receiptSection
                    deleteButton
                }
                .padding(.horizontal, 20)
                .padding(.top, 8)
                .padding(.bottom, 120)
            }
            .scrollDismissesKeyboard(.interactively)
            .vestryScrollEdgeEffect()
        }
        .navigationTitle("修改流水")
        .navigationBarTitleDisplayMode(.inline)
        .safeAreaInset(edge: .bottom) { saveAction }
        .onChange(of: selectedPhoto) { _, item in
            guard let item else { return }
            Task {
                if let data = try? await item.loadTransferable(type: Data.self) {
                    receiptImageData = data
                    receiptFilename = "receipt-\(UUID().uuidString.prefix(8)).jpg"
                }
            }
        }
        .confirmationDialog("删除这笔流水？", isPresented: $showingDeleteConfirmation, titleVisibility: .visible) {
            Button("删除流水", role: .destructive, action: delete)
            Button("取消", role: .cancel) {}
        } message: {
            Text(transaction.remoteTransactionID == nil ? "这会从此 iPhone 删除流水。" : "删除操作会同步到同一 Vestry 账本。")
        }
        .alert("无法保存修改", isPresented: Binding(
            get: { errorMessage != nil },
            set: { if !$0 { errorMessage = nil } }
        )) {
            Button("好") { errorMessage = nil }
        } message: {
            Text(errorMessage ?? "请稍后重试。")
        }
    }

    private var editorHeader: some View {
        HStack {
            SyncStatusPill(state: transaction.syncState)
            Spacer()
            Label("修订 \(transaction.revision)", systemImage: "clock.arrow.trianglehead.counterclockwise.rotate.90")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
    }

    private var kindPicker: some View {
        GlassEffectContainer(spacing: 8) {
            HStack(spacing: 8) {
                ForEach(TransactionKind.allCases) { candidate in
                    Button {
                        withAnimation(.smooth(duration: 0.28)) {
                            kind = candidate
                            if candidate == .transfer {
                                categoryID = nil
                                businessTag = ""
                            } else {
                                destinationAccountID = nil
                            }
                        }
                    } label: {
                        Label(candidate.title, systemImage: candidate.symbol)
                            .font(.subheadline.weight(.semibold))
                            .frame(maxWidth: .infinity, minHeight: 46)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(kind == candidate ? .white : .primary)
                    .glassEffect(
                        .regular
                            .tint(kind == candidate ? VestryDesign.cobalt : nil)
                            .interactive(),
                        in: .capsule
                    )
                    .accessibilityAddTraits(kind == candidate ? .isSelected : [])
                }
            }
        }
    }

    private var amountSection: some View {
        VStack(alignment: .leading, spacing: 10) {
            SectionEyebrow(text: "金额")
            HStack(alignment: .firstTextBaseline) {
                Text(transaction.currencyCode == "HKD" ? "HK$" : transaction.currencyCode)
                    .font(.title2.weight(.medium))
                    .foregroundStyle(.secondary)
                TextField("0.00", text: $amountText)
                    .font(.system(size: 46, weight: .medium, design: .rounded))
                    .keyboardType(.decimalPad)
            }
            TextField("描述", text: $descriptionText)
                .font(.title3.weight(.medium))
        }
        .padding(20)
        .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))
    }

    private var detailsSection: some View {
        VStack(spacing: 0) {
            MenuRow(
                label: kind == .transfer ? "转出账户" : "账户",
                systemImage: "creditcard",
                value: accounts.first { $0.id == accountID }?.displayName ?? "选择账户"
            ) {
                ForEach(accounts.filter { !$0.isArchived }) { account in
                    Button(account.displayName) {
                        accountID = account.id
                        if destinationAccountID == account.id { destinationAccountID = nil }
                    }
                }
            }

            if kind == .transfer {
                Divider()
                MenuRow(
                    label: "转入账户",
                    systemImage: "arrow.down.to.line.compact",
                    value: accounts.first { $0.id == destinationAccountID }?.displayName ?? "选择账户"
                ) {
                    ForEach(accounts.filter { !$0.isArchived && $0.id != accountID }) { account in
                        Button(account.displayName) { destinationAccountID = account.id }
                    }
                }
            } else {
                Divider()
                MenuRow(label: "分类（叶子）", systemImage: "tag", value: categories.first { $0.id == categoryID }?.fullPath ?? "未分类") {
                    Button("未分类") { categoryID = nil }
                    ForEach(eligibleCategories) { category in
                        Button(category.fullPath) { categoryID = category.id }
                    }
                }
                Divider()
                MenuRow(
                    label: "Business Tag",
                    systemImage: "briefcase",
                    value: BusinessTag(rawValue: businessTag)?.title ?? "无"
                ) {
                    Button("无") { businessTag = "" }
                    ForEach(BusinessTag.allCases) { tag in
                        Button(tag.title) { businessTag = tag.rawValue }
                    }
                }
            }
            Divider()
            DatePicker("日期", selection: $date, displayedComponents: [.date, .hourAndMinute])
            Divider()
            TextField("备注", text: $note, axis: .vertical)
                .lineLimit(2 ... 5)
                .padding(.vertical, 16)
            Text("备注和收据保存在此 iPhone；账务字段会同步到 Vestry 账本。")
                .font(.caption2)
                .foregroundStyle(.tertiary)
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.bottom, 14)
        }
        .padding(.horizontal, 18)
        .background(.background.opacity(0.76), in: .rect(cornerRadius: 24))
    }

    private var receiptSection: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                SectionEyebrow(text: "收据")
                Spacer()
                PhotosPicker(selection: $selectedPhoto, matching: .images) {
                    Text(receiptImageData == nil ? "添加" : "更换")
                }
                .buttonStyle(.glass)
            }
            if let data = receiptImageData {
                HStack(spacing: 14) {
                    ReceiptThumbnail(data: data, size: 72)
                    Text(receiptFilename ?? "收据图片")
                        .font(.subheadline.weight(.medium))
                    Spacer()
                    Button(role: .destructive) {
                        receiptImageData = nil
                        receiptFilename = nil
                        selectedPhoto = nil
                    } label: {
                        Image(systemName: "xmark")
                    }
                    .buttonStyle(.glass)
                }
            }
        }
    }

    private var deleteButton: some View {
        Button("删除流水", role: .destructive) { showingDeleteConfirmation = true }
            .frame(maxWidth: .infinity)
            .padding(.vertical, 10)
    }

    private var saveAction: some View {
        VStack(spacing: 7) {
            Button("保存修改", action: save)
                .font(.headline)
                .frame(maxWidth: .infinity, minHeight: 54)
                .buttonStyle(.glassProminent)
                .tint(VestryDesign.cobalt)
                .disabled(!isValid)
            Text("修改先写入本机，再自动同步")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(.horizontal, 20)
        .padding(.top, 10)
    }

    private func save() {
        guard let amount = MoneyInput.minorUnits(from: amountText),
              let account = accounts.first(where: { $0.id == accountID })
        else { return }
        if kind == .transfer {
            guard destinationAccountID != nil, destinationAccountID != account.id else { return }
        }
        transaction.kind = kind
        transaction.amountMinorUnits = amount
        transaction.descriptionText = descriptionText.trimmingCharacters(in: .whitespacesAndNewlines)
        transaction.transactionDate = date
        transaction.sourceAccountID = account.id
        transaction.sourceAccountName = account.displayName
        transaction.currencyCode = account.currencyCode
        let destination = accounts.first { $0.id == destinationAccountID }
        transaction.destinationAccountID = kind == .transfer ? destination?.id : nil
        transaction.destinationAccountName = kind == .transfer ? destination?.displayName : nil
        transaction.categoryID = kind == .transfer ? nil : categoryID
        transaction.categoryPath = kind == .transfer ? nil : categories.first { $0.id == categoryID }?.fullPath
        transaction.businessTag = kind == .transfer ? nil : businessTag.trimmingCharacters(in: .whitespacesAndNewlines).nilIfEmpty
        transaction.note = note
        transaction.receiptImageData = receiptImageData
        transaction.receiptFilename = receiptFilename
        transaction.markChanged()
        do {
            try modelContext.save()
            Task { await syncCoordinator.synchronize(context: modelContext) }
            dismiss()
        } catch {
            modelContext.rollback()
            errorMessage = error.localizedDescription
        }
    }

    private var isValid: Bool {
        guard MoneyInput.minorUnits(from: amountText) != nil,
              !descriptionText.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty,
              accountID != nil
        else { return false }
        if kind == .transfer {
            return destinationAccountID != nil && destinationAccountID != accountID
        }
        return true
    }

    private func delete() {
        if transaction.remoteTransactionID == nil {
            modelContext.delete(transaction)
        } else {
            transaction.isTombstoned = true
            transaction.markChanged()
        }
        do {
            try modelContext.save()
            Task { await syncCoordinator.synchronize(context: modelContext) }
            dismiss()
        } catch {
            modelContext.rollback()
            errorMessage = error.localizedDescription
        }
    }
}

private struct MenuRow<Content: View>: View {
    let label: String
    let systemImage: String
    let value: String
    @ViewBuilder var content: Content

    init(label: String, systemImage: String, value: String, @ViewBuilder content: () -> Content) {
        self.label = label
        self.systemImage = systemImage
        self.value = value
        self.content = content()
    }

    var body: some View {
        Menu {
            content
        } label: {
            HStack {
                Label(label, systemImage: systemImage)
                Spacer()
                Text(value).foregroundStyle(.secondary).lineLimit(1)
                Image(systemName: "chevron.right").font(.caption).foregroundStyle(.tertiary)
            }
            .padding(.vertical, 16)
        }
        .buttonStyle(.plain)
        .foregroundStyle(.primary)
    }
}

private extension String {
    var nilIfEmpty: String? { isEmpty ? nil : self }
}
