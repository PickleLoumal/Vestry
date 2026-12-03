import SwiftData
import SwiftUI

struct LedgerView: View {
    @ObserveInjection private var inject
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(sort: \CapturedTransaction.transactionDate, order: .reverse) private var allTransactions: [CapturedTransaction]

    @Query private var ledgers: [LedgerSnapshot]
    @Query(filter: #Predicate<AccountSnapshot> { !$0.isArchived }) private var accounts: [AccountSnapshot]
    @State private var search = ""
    @State private var kind: TransactionKind?
    @State private var syncFilter: LedgerFilter = .all
    @State private var capturePresentation: CapturePresentation?
    @State private var showingCreation = false
    @State private var deleting: CapturedTransaction?
    @State private var errorMessage: String?

    private var ledger: LedgerSnapshot? { ledgers.first }
    private var paired: Bool { syncCoordinator.isBound && ledger?.isIndependent != true }
    private var calendar: Calendar { ledger?.calendar ?? .current }
    private var transactions: [CapturedTransaction] {
        let query = search.trimmingCharacters(in: .whitespacesAndNewlines)
        return allTransactions.filter { row in
            guard !row.isTombstoned, kind == nil || row.kind == kind else { return false }
            if paired && syncFilter != .all && ((syncFilter == .posted) != (row.syncState == .posted)) { return false }
            let terms = [row.descriptionText, row.aiMerchant, row.sourceAccountName, row.destinationAccountName,
                         row.categoryPath, row.businessTag, row.note, row.currencyCode].compactMap { $0 } + row.additionalTags
            return query.isEmpty || terms.contains { $0.localizedCaseInsensitiveContains(query) }
        }
    }

    var body: some View {
        NavigationStack {
            ledgerContent
                .navigationTitle("流水")
                .searchable(text: $search, prompt: "搜索描述、账户、分类或标签")
                .toolbar {
                    ToolbarItem { LedgerSettingsButton() }
                    ToolbarItem { filterMenu }
                    ToolbarItem {
                        Button("新增流水", systemImage: "square.and.pencil") { capturePresentation = .create }
                            .disabled(accounts.isEmpty)
                    }
                }
                .sheet(item: $capturePresentation) { presentation in
                    CaptureView(transaction: presentation.transaction)
                        .presentationDetents([.large])
                        .presentationDragIndicator(.visible)
                }
                .sheet(isPresented: $showingCreation) { CreateIndependentLedgerView() }
                .confirmationDialog("删除这笔流水？", isPresented: Binding(
                    get: { deleting != nil }, set: { if !$0 { deleting = nil } }
                ), titleVisibility: .visible, presenting: deleting) { transaction in
                    Button("删除", role: .destructive) { remove(transaction) }
                }
                .alert("无法删除流水", isPresented: Binding(
                    get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } }
                )) { Button("好") {} } message: { Text(errorMessage ?? "") }
        }
        .enableInjection()
    }

    private var ledgerContent: some View {
        List {
            ForEach(groupedTransactions, id: \.day) { group in
                Section {
                    ForEach(group.transactions) { transaction in
                        Button {
                            capturePresentation = .edit(transaction)
                        } label: {
                            TransactionLedgerRow(transaction: transaction)
                        }
                        .buttonStyle(.plain)
                        .listRowBackground(Color.clear)
                        .listRowInsets(.init(top: 0, leading: 20, bottom: 0, trailing: 20))
                        .listRowSeparator(.hidden)
                        .swipeActions {
                            if !transaction.remoteReadOnly {
                                Button("删除", role: .destructive) { deleting = transaction }
                            }
                        }
                    }
                } header: {
                    Text(dayTitle(group.day))
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                        .textCase(nil)
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .listRowInsets(.init(top: 4, leading: 20, bottom: 4, trailing: 20))
                }
            }
        }
        .listStyle(.plain)
        .environment(\.defaultMinListRowHeight, 36)
        .contentMargins(.top, 0, for: .scrollContent)
        .scrollContentBackground(.hidden)
        .vestryScrollEdgeEffect()
        .refreshable {
            if paired { await syncCoordinator.synchronize(context: modelContext) }
        }
        .overlay {
            if transactions.isEmpty {
                if !search.isEmpty || kind != nil || (paired && syncFilter != .all) {
                    if search.isEmpty {
                        ContentUnavailableView("没有符合筛选条件的流水", systemImage: "line.3.horizontal.decrease.circle")
                    } else {
                        ContentUnavailableView.search(text: search)
                    }
                } else if ledger == nil && !paired && accounts.isEmpty {
                    ContentUnavailableView {
                        Label("开始记账", systemImage: "book.closed")
                    } actions: {
                        Button("创建本机账本") { showingCreation = true }
                    }
                } else if accounts.isEmpty && ledger?.isIndependent == true {
                    ContentUnavailableView("先添加账户", systemImage: "wallet.bifold",
                        description: Text("在「账户」页面添加现金、银行或其他账户后即可记账。"))
                } else {
                    ContentUnavailableView("还没有流水", systemImage: "tray")
                }
            }
        }
    }

    private var filterMenu: some View {
        Menu {
            Picker("交易类型", selection: $kind) {
                Text("全部类型").tag(nil as TransactionKind?)
                ForEach(TransactionKind.allCases) { Text($0.title).tag(Optional($0)) }
            }
            if paired {
                Picker("同步状态", selection: $syncFilter) {
                    ForEach(LedgerFilter.allCases) { Text($0.title).tag($0) }
                }
            }
        } label: {
            Label("筛选流水", systemImage: kind != nil || (paired && syncFilter != .all)
                ? "line.3.horizontal.decrease.circle.fill" : "line.3.horizontal.decrease.circle")
        }
    }

    private func remove(_ transaction: CapturedTransaction) {
        do {
            if ledger?.isIndependent == true {
                try IndependentLedger.delete(transaction, context: modelContext)
            } else {
                try modelContext.transaction {
                    transaction.isTombstoned = true
                    transaction.markChanged()
                }
                if paired { Task { await syncCoordinator.synchronize(context: modelContext) } }
            }
        } catch { errorMessage = error.localizedDescription }
    }

    private var groupedTransactions: [(day: Date, transactions: [CapturedTransaction])] {
        let grouped = Dictionary(grouping: transactions) {
            calendar.startOfDay(for: $0.transactionDate)
        }
        return grouped
            .map { (day: $0.key, transactions: $0.value.sorted { $0.transactionDate > $1.transactionDate }) }
            .sorted { $0.day > $1.day }
    }

    private func dayTitle(_ day: Date) -> String {
        let formatter = RelativeDateTimeFormatter()
        formatter.calendar = calendar
        formatter.dateTimeStyle = .named
        formatter.unitsStyle = .full
        let title = formatter.localizedString(
            for: calendar.startOfDay(for: day),
            relativeTo: calendar.startOfDay(for: .now)
        )
        guard let firstCharacter = title.first else { return title }
        return String(firstCharacter).uppercased(with: .current) + String(title.dropFirst())
    }
}

private enum CapturePresentation: Identifiable {
    case create
    case edit(CapturedTransaction)

    var id: String {
        switch self {
        case .create:
            "create"
        case let .edit(transaction):
            "edit-\(transaction.captureID.uuidString)"
        }
    }

    var transaction: CapturedTransaction? {
        switch self {
        case .create: nil
        case let .edit(transaction): transaction
        }
    }
}

private enum LedgerFilter: String, CaseIterable, Identifiable {
    case all, pending, posted
    var id: String { rawValue }
    var title: String {
        switch self {
        case .all: "全部"
        case .pending: "待同步"
        case .posted: "已同步"
        }
    }
}

private struct TransactionLedgerRow: View {
    @ObserveInjection private var inject
    let transaction: CapturedTransaction

    var body: some View {
        HStack(spacing: 10) {
            SyncStatusPill(state: transaction.syncState)

            Text(transaction.aiMerchant ?? transaction.descriptionText)
                .font(.footnote)
                .fontWeight(.regular)
                .foregroundStyle(.primary)
                .lineLimit(1)

            Spacer(minLength: 8)

            MoneyParts(
                amount: transaction.remoteAmountDecimal.flatMap { Decimal(string: $0, locale: Locale(identifier: "en_US_POSIX")) }
                    ?? Decimal(transaction.amountMinorUnits) / 100,
                currencyCode: transaction.currencyCode,
                sign: amountSign
            )
            .foregroundStyle(.primary)
        }
        .frame(minHeight: 36)
        .contentShape(.rect)
        .enableInjection()
    }

    private var amountSign: String {
        switch transaction.kind {
        case .expense: "−"
        case .income: "+"
        case .transfer: ""
        }
    }
}
