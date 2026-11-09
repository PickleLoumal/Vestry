import SwiftData
import SwiftUI

struct LedgerView: View {
    @Environment(\.modelContext) private var context
    @Environment(SyncCoordinator.self) private var sync
    @Query(sort: \CapturedTransaction.transactionDate, order: .reverse) private var allTransactions: [CapturedTransaction]
    @Query private var ledgers: [LedgerSnapshot]
    @Query(filter: #Predicate<AccountSnapshot> { !$0.isArchived }) private var accounts: [AccountSnapshot]
    @State private var selectedKind: TransactionKind?
    @State private var search = ""
    @State private var adding = false
    @State private var addingAccount = false
    @State private var editing: CapturedTransaction?
    @State private var deleting: CapturedTransaction?
    @State private var error: String?

    private var transactions: [CapturedTransaction] {
        allTransactions.filter {
            !$0.isTombstoned && $0.sourceAccountID?.hasPrefix("preview-") != true &&
            (selectedKind == nil || $0.kind == selectedKind) &&
            (search.isEmpty || $0.descriptionText.localizedStandardContains(search) || $0.sourceAccountName.localizedStandardContains(search))
        }
    }
    private var calendar: Calendar {
        ledgers.first.map(LocalLedgerService.calendar) ?? .current
    }
    private var groups: [(day: Date, entries: [CapturedTransaction])] {
        Dictionary(grouping: transactions) { calendar.startOfDay(for: $0.transactionDate) }
            .map { (day: $0.key, entries: $0.value) }.sorted { $0.day > $1.day }
    }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    Picker("流水类型", selection: $selectedKind) {
                        Text("全部").tag(Optional<TransactionKind>.none)
                        ForEach(TransactionKind.allCases) { Text($0.title).tag(Optional($0)) }
                    }.pickerStyle(.segmented)
                }.listRowBackground(Color.clear).listRowSeparator(.hidden)
                ForEach(groups, id: \.day) { group in
                    Section {
                        ForEach(group.entries) { transaction in
                            Button { editing = transaction } label: { TransactionLedgerRow(transaction: transaction) }
                                .buttonStyle(.plain)
                                .swipeActions(allowsFullSwipe: false) {
                                    Button("删除", role: .destructive) { deleting = transaction }
                                }
                                .listRowSeparator(.hidden)
                        }
                    } header: {
                        Text(group.day.formatted(.dateTime.month().day().weekday()))
                            .textCase(nil).font(.caption.weight(.medium))
                    }
                }
                if let error { InlineFailure(message: error).listRowBackground(Color.clear) }
            }
            .listStyle(.insetGrouped)
            .scrollContentBackground(.hidden)
            .background(VestryDesign.canvas)
            .navigationTitle("流水")
            .searchable(text: $search, prompt: "搜索流水")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { MobileSettingsButton() }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("记一笔", systemImage: "plus") {
                        if accounts.contains(where: { !$0.id.hasPrefix("preview-") }) { adding = true }
                        else if ledgers.first?.isIndependent == true { addingAccount = true }
                    }.disabled(accounts.isEmpty && ledgers.first?.isIndependent != true)
                }
            }
            .overlay {
                if transactions.isEmpty {
                    ContentUnavailableView {
                        Label(search.isEmpty ? "还没有流水" : "没有找到流水", systemImage: "list.bullet.rectangle.portrait")
                    } actions: {
                        if search.isEmpty && (!accounts.isEmpty || ledgers.first?.isIndependent == true) {
                            Button(accounts.isEmpty ? "添加账户" : "记一笔", systemImage: "plus") {
                                if accounts.isEmpty { addingAccount = true } else { adding = true }
                            }.buttonStyle(.borderedProminent)
                        }
                    }.allowsHitTesting(true)
                }
            }
            .refreshable { await sync.synchronize(context: context) }
            .sheet(isPresented: $adding) { CaptureView() }
            .sheet(item: $editing) { CaptureView(transaction: $0) }
            .sheet(isPresented: $addingAccount) { AccountEditor() }
            .confirmationDialog("删除流水？", isPresented: Binding(get: { deleting != nil }, set: { if !$0 { deleting = nil } })) {
                Button("删除", role: .destructive) {
                    guard let deleting else { return }
                    do {
                        try LocalLedgerService.delete(deleting, context: context)
                        self.deleting = nil
                        Task { await sync.synchronize(context: context) }
                    } catch { self.error = error.localizedDescription }
                }
            }
        }
    }
}

private struct TransactionLedgerRow: View {
    let transaction: CapturedTransaction
    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: transaction.kind.symbol)
                .font(.system(size: 16, weight: .medium))
                .foregroundStyle(transaction.kind == .income ? VestryDesign.success : Color.primary)
                .frame(width: 40, height: 40)
                .background(VestryDesign.canvas, in: .rect(cornerRadius: 13))
            VStack(alignment: .leading, spacing: 6) {
                Text(transaction.aiMerchant ?? transaction.descriptionText)
                    .font(.subheadline.weight(.medium)).lineLimit(1)
                Text([transaction.sourceAccountName, transaction.categoryPath].compactMap { $0 }.filter { !$0.isEmpty }.joined(separator: " · "))
                    .font(.caption).foregroundStyle(.secondary).lineLimit(1)
            }
            Spacer(minLength: 8)
            VStack(alignment: .trailing, spacing: 6) {
                FinanceAmount(amount: transaction.kind == .expense ? -transaction.decimalAmount : transaction.decimalAmount,
                    currency: transaction.currencyCode)
                if transaction.syncState != .local && transaction.syncState != .posted {
                    Text(transaction.syncState.title).font(.caption2).foregroundStyle(.secondary)
                }
            }
        }.padding(.vertical, 8).contentShape(.rect)
    }
}
