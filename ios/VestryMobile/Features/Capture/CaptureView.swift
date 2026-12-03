import SwiftData
import SwiftUI
import UIKit

struct CaptureView: View {
    @ObserveInjection private var inject
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(filter: #Predicate<AccountSnapshot> { !$0.isArchived }, sort: \AccountSnapshot.sortOrder) private var accounts: [AccountSnapshot]
    @Query(filter: #Predicate<CategorySnapshot> { !$0.isArchived }, sort: \CategorySnapshot.sortOrder) private var categories: [CategorySnapshot]

    @Query(filter: #Predicate<TagSnapshot> { !$0.isArchived }, sort: \TagSnapshot.name) private var syncedTags: [TagSnapshot]
    @Query private var ledgers: [LedgerSnapshot]

    @State private var viewModel: CaptureViewModel
    @StateObject private var pickerPresenter = IndependentPagePresenter()
    @State private var amountFieldWidth: CGFloat = 56
    @State private var suspendedField: Field?
    @FocusState private var focusedField: Field?

    private let transaction: CapturedTransaction?

    init(transaction: CapturedTransaction? = nil) {
        self.transaction = transaction
        _viewModel = State(initialValue: CaptureViewModel(transaction: transaction))
    }

    enum Field { case amount, description }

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
                VStack(spacing: 0) {
                    captureHeader

                    if let message = transaction?.lastSyncError {
                        Text(message)
                            .font(.footnote)
                            .foregroundStyle(.orange)
                            .padding(.horizontal, 20)
                    }

                    captureBody
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .safeAreaInset(edge: .bottom, spacing: 8) {
                attributeControls
                    .padding(.horizontal, 20)
                    .padding(.vertical, 8)
            }
            .task {
                viewModel.prepare(accounts: accounts)
            }
            .background {
                PresentationDidAppearObserver {
                    focusedField = .amount
                }
                .frame(width: 0, height: 0)
            }
            .alert("无法保存流水", isPresented: Binding(
                get: { viewModel.errorMessage != nil },
                set: { if !$0 { viewModel.errorMessage = nil } }
            )) {
                Button("好") { viewModel.errorMessage = nil }
            } message: {
                Text(viewModel.errorMessage ?? "请稍后重试。")
            }
        }
        .enableInjection()
    }

    private var captureHeader: some View {
        ZStack {
            HStack {
                Button {
                    dismiss()
                } label: {
                    Image(systemName: "xmark")
                        .font(.body.weight(.medium))
                        .imageScale(.medium)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .foregroundStyle(VestryDesign.accent)
                .glassEffect(.regular.interactive(), in: .circle)
                .accessibilityLabel("关闭")

                Spacer()

                Button(action: save) {
                    Image(systemName: "arrow.up")
                        .font(.body.weight(.semibold))
                        .imageScale(.medium)
                        .frame(width: 44, height: 44)
                }
                .buttonStyle(.plain)
                .foregroundStyle(VestryDesign.accent)
                .glassEffect(.regular.interactive(), in: .circle)
                .disabled(!viewModel.draft.isValid)
                .accessibilityLabel("保存流水")
            }

            kindPicker
        }
        .padding(.horizontal, 20)
        .padding(.top, 28)
        .padding(.bottom, 8)
    }

    private var kindPicker: some View {
        Menu {
            Picker("流水类型", selection: Binding(
                get: { viewModel.draft.kind },
                set: { viewModel.selectKind($0, accounts: accounts) }
            )) {
                ForEach(TransactionKind.allCases) { kind in
                    Label(kind.title, systemImage: kind.symbol).tag(kind)
                }
            }
            .pickerStyle(.inline)
        } label: {
            Label(viewModel.draft.kind.title, systemImage: viewModel.draft.kind.symbol)
                .font(.footnote.weight(.semibold))
                .imageScale(.small)
                .padding(.horizontal, 14)
                .frame(minHeight: 40)
        }
        .buttonStyle(.plain)
        .foregroundStyle(VestryDesign.ink)
        .glassEffect(.regular.interactive(), in: .capsule)
        .accessibilityLabel("流水类型")
        .accessibilityValue(viewModel.draft.kind.title)
    }

    private var captureBody: some View {
        GeometryReader { proxy in
            VStack(spacing: 0) {
                amountEditor
                    .frame(height: min(max(proxy.size.height * 0.34, 132), 200))

                descriptionEditor
                    .frame(maxWidth: .infinity, maxHeight: .infinity)
            }
            .padding(.horizontal, 20)
        }
    }

    private var amountEditor: some View {
        HStack(alignment: .firstTextBaseline, spacing: 5) {
            TextField("0.00", text: $viewModel.draft.amountText)
                .font(.system(size: 44, weight: .medium, design: .rounded).monospacedDigit())
                .multilineTextAlignment(.trailing)
                .keyboardType(.decimalPad)
                .focused($focusedField, equals: .amount)
                .minimumScaleFactor(0.7)
                .lineLimit(1)
                .frame(width: amountFieldWidth)
                .background {
                    Text(viewModel.draft.amountText.isEmpty ? "0.00" : viewModel.draft.amountText)
                        .font(.system(size: 44, weight: .medium, design: .rounded).monospacedDigit())
                        .fixedSize()
                        .hidden()
                        .background {
                            GeometryReader { proxy in
                                Color.clear.preference(
                                    key: AmountFieldWidthKey.self,
                                    value: proxy.size.width
                                )
                            }
                        }
                }
                .accessibilityLabel("金额")
                .onChange(of: viewModel.draft.amountText) { _, value in
                    let grouped = MoneyInput.groupedEditingText(value)
                    if grouped != value {
                        viewModel.draft.amountText = grouped
                    }
                }

            Text(viewModel.draft.currencyCode.uppercased())
                .font(.subheadline.weight(.medium))
                .foregroundStyle(.secondary)
        }
        .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .center)
        .onPreferenceChange(AmountFieldWidthKey.self) { width in
            amountFieldWidth = min(max(width + 4, 68), 300)
        }
    }

    private var descriptionEditor: some View {
        ZStack(alignment: .topLeading) {
            if viewModel.draft.descriptionText.isEmpty {
                Text(descriptionPrompt)
                    .font(.footnote)
                    .foregroundStyle(.tertiary)
                    .padding(.top, 8)
                    .allowsHitTesting(false)
            }

            TextEditor(text: $viewModel.draft.descriptionText)
                .font(.footnote)
                .textInputAutocapitalization(.sentences)
                .focused($focusedField, equals: .description)
                .scrollContentBackground(.hidden)
                .padding(.horizontal, -5)
                .accessibilityLabel(descriptionPrompt)
        }
        .contentShape(Rectangle())
        .onTapGesture {
            focusedField = .description
        }
    }

    private var attributeControls: some View {
        GlassEffectContainer(spacing: 0) {
            ScrollView(.horizontal) {
                HStack(spacing: 10) {
                    dateAttributeControl
                    currencyAttributeControl

                    Button {
                        present(.sourceAccount)
                    } label: {
                        Label(selectedAccount?.displayName ?? "选择账户", systemImage: selectedAccount?.symbolName ?? "wallet.bifold")
                            .font(.footnote.weight(.medium))
                            .imageScale(.medium)
                            .padding(.horizontal, 10)
                            .frame(height: 36)
                    }
                    .buttonStyle(.plain)
                    .foregroundStyle(.primary)
                    .glassEffect(.regular.interactive(), in: .capsule)
                    .frame(minHeight: 44)

                    if viewModel.draft.kind == .transfer {
                        Button {
                            present(.destinationAccount)
                        } label: {
                            Label(
                                selectedDestinationAccount?.displayName ?? "选择转入账户",
                                systemImage: "arrow.down.to.line.compact"
                            )
                            .font(.footnote.weight(.medium))
                            .imageScale(.medium)
                            .padding(.horizontal, 10)
                            .frame(height: 36)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.primary)
                        .glassEffect(.regular.interactive(), in: .capsule)
                        .frame(minHeight: 44)
                    } else {
                        Button {
                            present(.category)
                        } label: {
                            Label(selectedCategory?.name ?? "选择分类", systemImage: "square.stack.3d.up")
                                .font(.footnote.weight(.medium))
                                .imageScale(.medium)
                                .padding(.horizontal, 10)
                                .frame(height: 36)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.primary)
                        .glassEffect(.regular.interactive(), in: .capsule)
                        .frame(minHeight: 44)

                        Button {
                            present(.businessTag)
                        } label: {
                            Label(selectedTagTitle, systemImage: "number")
                                .font(.footnote.weight(.medium))
                                .imageScale(.medium)
                                .padding(.horizontal, 10)
                                .frame(height: 36)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.primary)
                        .glassEffect(.regular.interactive(), in: .capsule)
                        .frame(minHeight: 44)
                    }
                }
                .padding(.vertical, 4)
            }
            .scrollIndicators(.hidden)
            .defaultScrollAnchor(.leading)
        }
    }

    private var dateAttributeControl: some View {
        Button {
            present(.date)
        } label: {
            HStack(spacing: 7) {
                Image(systemName: "calendar")
                    .imageScale(.medium)
                Text(relativeDateLabel)
                    .font(.footnote.weight(.medium))
            }
            .padding(.horizontal, 10)
            .frame(height: 36)
        }
        .buttonStyle(.plain)
        .foregroundStyle(.primary)
        .glassEffect(.regular.interactive(), in: .capsule)
        .frame(minHeight: 44)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel("日期")
        .accessibilityValue(dateLabel(viewModel.draft.transactionDate))
    }

    private func dateLabel(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.dateStyle = .medium
        formatter.timeZone = ledgers.first?.calendar.timeZone ?? .current
        return formatter.string(from: date)
    }

    private var relativeDateLabel: String {
        let calendar = ledgers.first?.calendar ?? .current
        let start = calendar.startOfDay(for: viewModel.draft.transactionDate)
        let today = calendar.startOfDay(for: .now)
        let dayOffset = calendar.dateComponents([.day], from: today, to: start).day ?? 0
        switch dayOffset {
        case -1: return "昨天"
        case 0: return "今天"
        case 1: return "明天"
        default:
            let formatter = RelativeDateTimeFormatter()
            formatter.calendar = calendar
            formatter.dateTimeStyle = .named
            return formatter.localizedString(for: start, relativeTo: today)
        }
    }

    private var currencyAttributeControl: some View {
        Button {
            present(.currency)
        } label: {
            HStack(spacing: 7) {
                CurrencyFlagIcon(code: viewModel.draft.currencyCode)
                Text(viewModel.draft.currencyCode.uppercased())
                    .font(.footnote.weight(.medium))
            }
            .padding(.horizontal, 10)
            .frame(height: 36)
        }
        .buttonStyle(.plain)
        .foregroundStyle(.primary)
        .glassEffect(.regular.interactive(), in: .capsule)
        .frame(minHeight: 44)
        .accessibilityLabel("货币")
        .accessibilityValue(viewModel.draft.currencyCode.uppercased())
    }

    private func selectionPanel(for picker: CapturePicker) -> some View {
        let options = pickerOptions(for: picker)

        return IndependentPickerPanel(title: picker.title, onDismiss: dismissPicker) {
            ScrollView {
                LazyVStack(spacing: 2) {
                    ForEach(options) { option in
                        Button {
                            select(option, for: picker)
                        } label: {
                            HStack(spacing: 12) {
                                if let currencyCode = option.currencyCode {
                                    CurrencyFlagIcon(code: currencyCode)
                                        .frame(width: 20)
                                } else {
                                    Image(systemName: option.systemImage)
                                        .font(.footnote)
                                        .frame(width: 20)
                                }
                                Text(option.title)
                                    .font(.footnote)
                                    .lineLimit(1)
                                if let detail = option.detail {
                                    Text(detail)
                                        .font(.footnote)
                                        .foregroundStyle(.secondary)
                                        .lineLimit(1)
                                }
                                Spacer()
                                if option.isSelected {
                                    Image(systemName: "checkmark")
                                        .font(.footnote.weight(.semibold))
                                        .frame(width: 42)
                                }
                            }
                            .frame(minHeight: 42)
                            .contentShape(.rect)
                        }
                        .buttonStyle(.plain)
                        .foregroundStyle(.primary)
                    }
                }
            }
            .scrollIndicators(.hidden)
            .frame(height: min(CGFloat(options.count) * 44, 352))
        }
    }

    private var calendarPanel: some View {
        DatePicker(
            "日期",
            selection: $viewModel.draft.transactionDate,
            displayedComponents: .date
        )
        .labelsHidden()
        .environment(\.timeZone, ledgers.first?.calendar.timeZone ?? .current)
        .datePickerStyle(.graphical)
        .tint(VestryDesign.accent)
        .frame(width: 320)
        .scaleEffect(0.86)
        .frame(width: 300, height: 306)
        .padding(8)
        .background(.regularMaterial, in: .rect(cornerRadius: 30))
        .shadow(color: .black.opacity(0.12), radius: 20, y: 8)
        .onChange(of: viewModel.draft.transactionDate) { _, _ in
            dismissPicker()
        }
    }

    private func present(_ picker: CapturePicker) {
        if !pickerPresenter.isPresented {
            suspendedField = focusedField
            focusedField = nil
        }
        pickerPresenter.present(AnyView(
            pickerPage(for: picker)
                .transaction { $0.disablesAnimations = true }
        ))
    }

    private func dismissPicker() {
        let fieldToRestore = suspendedField
        suspendedField = nil
        focusedField = fieldToRestore
        pickerPresenter.dismiss()
    }

    private func pickerPage(for picker: CapturePicker) -> some View {
        IndependentPickerPage(onDismiss: dismissPicker) {
            if picker == .customDate {
                calendarPanel
            } else {
                selectionPanel(for: picker)
            }
        }
    }

    private func pickerOptions(for picker: CapturePicker) -> [CapturePickerOption] {
        switch picker {
        case .sourceAccount:
            accounts.filter { !$0.isArchived }.map { account in
                CapturePickerOption(
                    id: account.id,
                    title: account.displayName,
                    systemImage: account.symbolName,
                    isSelected: viewModel.draft.sourceAccountID == account.id
                )
            }
        case .destinationAccount:
            accounts.filter { !$0.isArchived && $0.id != viewModel.draft.sourceAccountID && $0.currencyCode == viewModel.draft.currencyCode }.map { account in
                CapturePickerOption(
                    id: account.id,
                    title: account.displayName,
                    systemImage: account.symbolName,
                    isSelected: viewModel.draft.destinationAccountID == account.id
                )
            }
        case .currency:
            availableCurrencyCodes.map { code in
                CapturePickerOption(
                    id: code,
                    title: code,
                    systemImage: "banknote",
                    isSelected: viewModel.draft.currencyCode.uppercased() == code,
                    detail: Locale.current.localizedString(forCurrencyCode: code),
                    currencyCode: code
                )
            }
        case .category:
            [CapturePickerOption(
                id: CapturePickerOption.noneID,
                title: "暂不分类",
                systemImage: "circle.slash",
                isSelected: viewModel.draft.categoryID == nil
            )] + eligibleCategories.map { category in
                CapturePickerOption(
                    id: category.id,
                    title: category.fullPath,
                    systemImage: category.symbolName,
                    isSelected: viewModel.draft.categoryID == category.id
                )
            }
        case .businessTag:
            [CapturePickerOption(
                id: CapturePickerOption.noneID,
                title: "无标签",
                systemImage: "circle.slash",
                isSelected: viewModel.draft.businessTag == nil && viewModel.draft.additionalTags.isEmpty
            )] + tagOptions.map { tag in
                CapturePickerOption(
                    id: tag.id,
                    title: BusinessTag(rawValue: tag.name)?.title ?? tag.name,
                    systemImage: BusinessTag(rawValue: tag.name)?.symbol ?? "tag",
                    isSelected: viewModel.draft.businessTag == tag.id || viewModel.draft.additionalTags.contains(tag.id)
                )
            }
        case .date:
            dateOptions
        case .customDate:
            []
        }
    }

    private var selectedTagTitle: String {
        let business = viewModel.draft.businessTag.map { BusinessTag(rawValue: $0)?.title ?? $0 }
        let names = [business].compactMap { $0 } + viewModel.draft.additionalTags
        return names.isEmpty ? "标签" : names.joined(separator: " · ")
    }

    private var availableCurrencyCodes: [String] {
        Array(Set(accounts.map(\.currencyCode))).sorted()
    }

    private var tagOptions: [(id: String, name: String, isBusiness: Bool)] {
        if !ledgers.isEmpty { return syncedTags.map { ($0.id, $0.name, $0.isBusiness) } }
        return BusinessTag.allCases.map { ($0.rawValue, $0.rawValue, true) }
    }

    private var dateOptions: [CapturePickerOption] {
        let calendar = ledgers.first?.calendar ?? .current
        let now = Date.now
        let yesterday = calendar.date(byAdding: .day, value: -1, to: now) ?? now
        let weekAgo = calendar.date(byAdding: .day, value: -7, to: now) ?? now

        return [
            CapturePickerOption(
                id: "today",
                title: "今天",
                systemImage: "calendar",
                isSelected: calendar.isDate(viewModel.draft.transactionDate, inSameDayAs: now),
                detail: dateLabel(now)
            ),
            CapturePickerOption(
                id: "yesterday",
                title: "昨天",
                systemImage: "calendar",
                isSelected: calendar.isDate(viewModel.draft.transactionDate, inSameDayAs: yesterday),
                detail: dateLabel(yesterday)
            ),
            CapturePickerOption(
                id: "weekAgo",
                title: "一周前",
                systemImage: "calendar",
                isSelected: calendar.isDate(viewModel.draft.transactionDate, inSameDayAs: weekAgo),
                detail: dateLabel(weekAgo)
            ),
            CapturePickerOption(
                id: "custom",
                title: "自定义…",
                systemImage: "calendar.badge.plus",
                isSelected: false
            ),
        ]
    }

    private func select(_ option: CapturePickerOption, for picker: CapturePicker) {
        switch picker {
        case .sourceAccount:
            if let account = accounts.first(where: { $0.id == option.id }) {
                viewModel.selectAccount(account)
                if let destination = selectedDestinationAccount,
                   destination.id == account.id || destination.currencyCode != account.currencyCode {
                    viewModel.draft.destinationAccountID = nil
                }
            }
        case .destinationAccount:
            viewModel.draft.destinationAccountID = option.id
        case .currency:
            if viewModel.draft.currencyCode != option.id {
                viewModel.draft.currencyCode = option.id
                viewModel.draft.sourceAccountID = nil
                viewModel.draft.destinationAccountID = nil
                let matching = accounts.filter { $0.currencyCode == option.id }
                if matching.count == 1 { viewModel.selectAccount(matching[0]) }
            }
        case .category:
            viewModel.draft.categoryID = option.id == CapturePickerOption.noneID ? nil : option.id
        case .businessTag:
            if option.id == CapturePickerOption.noneID {
                viewModel.draft.businessTag = nil
                viewModel.draft.additionalTags = []
            } else if tagOptions.first(where: { $0.id == option.id })?.isBusiness == true {
                viewModel.draft.businessTag = viewModel.draft.businessTag == option.id ? nil : option.id
            } else if viewModel.draft.additionalTags.contains(option.id) {
                viewModel.draft.additionalTags.removeAll { $0 == option.id }
            } else {
                viewModel.draft.additionalTags.append(option.id)
            }
        case .date:
            let calendar = ledgers.first?.calendar ?? .current
            switch option.id {
            case "today":
                viewModel.draft.transactionDate = .now
            case "yesterday":
                viewModel.draft.transactionDate = calendar.date(byAdding: .day, value: -1, to: .now) ?? .now
            case "weekAgo":
                viewModel.draft.transactionDate = calendar.date(byAdding: .day, value: -7, to: .now) ?? .now
            case "custom":
                present(.customDate)
                return
            default:
                break
            }
        case .customDate:
            return
        }
        dismissPicker()
    }

    private func save() {
        do {
            _ = try viewModel.save(
                transaction: transaction,
                context: modelContext,
                accounts: accounts,
                categories: categories
            )
            focusedField = nil
            if syncCoordinator.isBound && ledgers.first?.isIndependent != true {
                Task { await syncCoordinator.synchronize(context: modelContext) }
            }
            dismiss()
        } catch {
            viewModel.errorMessage = error.localizedDescription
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

private struct PresentationDidAppearObserver: UIViewControllerRepresentable {
    let action: @MainActor () -> Void

    func makeUIViewController(context: Context) -> ObserverViewController {
        ObserverViewController(action: action)
    }

    func updateUIViewController(_ controller: ObserverViewController, context: Context) {
        controller.action = action
    }

    final class ObserverViewController: UIViewController {
        var action: @MainActor () -> Void
        private var hasAppeared = false

        init(action: @escaping @MainActor () -> Void) {
            self.action = action
            super.init(nibName: nil, bundle: nil)
            view.isHidden = true
        }

        @available(*, unavailable)
        required init?(coder: NSCoder) {
            fatalError("init(coder:) has not been implemented")
        }

        override func viewDidAppear(_ animated: Bool) {
            super.viewDidAppear(animated)
            guard !hasAppeared else { return }
            hasAppeared = true
            action()
        }
    }
}

private enum CapturePicker: String, Identifiable, Equatable {
    case sourceAccount
    case destinationAccount
    case currency
    case category
    case businessTag
    case date
    case customDate

    var id: String { rawValue }

    var title: String {
        switch self {
        case .sourceAccount: "账户"
        case .destinationAccount: "转入账户"
        case .currency: "货币"
        case .category: "分类"
        case .businessTag: "支出标签"
        case .date: "日期"
        case .customDate: "自定义日期"
        }
    }
}

private struct CapturePickerOption: Identifiable {
    static let noneID = "__none__"

    let id: String
    let title: String
    let systemImage: String
    let isSelected: Bool
    let detail: String?
    let currencyCode: String?

    init(
        id: String,
        title: String,
        systemImage: String,
        isSelected: Bool,
        detail: String? = nil,
        currencyCode: String? = nil
    ) {
        self.id = id
        self.title = title
        self.systemImage = systemImage
        self.isSelected = isSelected
        self.detail = detail
        self.currencyCode = currencyCode
    }
}

private struct AmountFieldWidthKey: PreferenceKey {
    static let defaultValue: CGFloat = 56

    static func reduce(value: inout CGFloat, nextValue: () -> CGFloat) {
        value = max(value, nextValue())
    }
}
