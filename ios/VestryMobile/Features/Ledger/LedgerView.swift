import SwiftData
import SwiftUI

struct LedgerView: View {
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(sort: \CapturedTransaction.transactionDate, order: .reverse) private var allTransactions: [CapturedTransaction]

    @State private var searchText = ""
    @State private var selectedFilter: LedgerFilter = .all

    private var transactions: [CapturedTransaction] {
        allTransactions.filter { transaction in
            guard !transaction.isTombstoned else { return false }
            let matchesFilter = switch selectedFilter {
            case .all: true
            case .pending: transaction.syncState != .posted
            case .posted: transaction.syncState == .posted
            }
            let query = searchText.trimmingCharacters(in: .whitespacesAndNewlines)
            let matchesSearch = query.isEmpty
                || transaction.descriptionText.localizedCaseInsensitiveContains(query)
                || transaction.sourceAccountName.localizedCaseInsensitiveContains(query)
                || (transaction.categoryPath?.localizedCaseInsensitiveContains(query) ?? false)
            return matchesFilter && matchesSearch
        }
    }

    private var todayExpense: [String: Int64] {
        Dictionary(grouping: allTransactions.filter {
            !$0.isTombstoned && $0.kind == .expense && Calendar.current.isDateInToday($0.transactionDate)
        }, by: \.currencyCode)
        .mapValues { transactions in transactions.reduce(0) { $0 + $1.amountMinorUnits } }
    }

    private var todayDining: [String: Int64] {
        Dictionary(grouping: allTransactions.filter {
                !$0.isTombstoned
                    && $0.kind == .expense
                    && Calendar.current.isDateInToday($0.transactionDate)
                    && ($0.categoryPath?.contains("餐饮") ?? false)
            }, by: \.currencyCode)
            .mapValues { transactions in transactions.reduce(0) { $0 + $1.amountMinorUnits } }
    }

    private var pendingCount: Int {
        allTransactions.filter { !$0.isTombstoned && $0.syncState != .posted }.count
    }

    var body: some View {
        NavigationStack {
            ZStack {
                VestryCanvas()
                Group {
                    if transactions.isEmpty {
                        ContentUnavailableView(
                            searchText.isEmpty ? "还没有流水" : "找不到流水",
                            systemImage: searchText.isEmpty ? "tray" : "magnifyingglass",
                            description: Text(searchText.isEmpty ? "保存第一笔日常流水后，它会出现在这里。" : "尝试更换关键词或同步状态。")
                        )
                    } else {
                        List {
                            Section {
                                DailyInsightView(
                                    totalMinorUnits: todayExpense,
                                    diningMinorUnits: todayDining,
                                    pendingCount: pendingCount
                                )
                                .listRowBackground(Color.clear)
                                .listRowInsets(.init(top: 4, leading: 20, bottom: 14, trailing: 20))
                                .listRowSeparator(.hidden)
                            }

                            ForEach(groupedTransactions, id: \.day) { group in
                                Section {
                                    ForEach(group.transactions) { transaction in
                                        NavigationLink {
                                            TransactionEditorView(transaction: transaction)
                                        } label: {
                                            TransactionLedgerRow(transaction: transaction)
                                        }
                                        .listRowBackground(Color.clear)
                                        .listRowInsets(.init(top: 8, leading: 20, bottom: 8, trailing: 14))
                                    }
                                } header: {
                                    Text(dayTitle(group.day))
                                        .font(.headline)
                                        .foregroundStyle(.primary)
                                        .textCase(nil)
                                }
                            }
                        }
                        .listStyle(.plain)
                        .scrollContentBackground(.hidden)
                        .vestryScrollEdgeEffect()
                    }
                }
            }
            .navigationTitle("流水")
            .navigationBarTitleDisplayMode(.large)
            .searchable(text: $searchText, prompt: "搜索流水")
            .toolbar {
                ToolbarItem(placement: .topBarTrailing) {
                    Menu {
                        Picker("同步状态", selection: $selectedFilter) {
                            ForEach(LedgerFilter.allCases) { filter in
                                Label(filter.title, systemImage: filter.systemImage).tag(filter)
                            }
                        }
                    } label: {
                        Image(systemName: "line.3.horizontal.decrease")
                    }
                    .accessibilityLabel("筛选流水")
                }
            }
            .refreshable {
                await syncCoordinator.synchronize(context: modelContext)
            }
        }
    }

    private var groupedTransactions: [(day: Date, transactions: [CapturedTransaction])] {
        let grouped = Dictionary(grouping: transactions) {
            Calendar.current.startOfDay(for: $0.transactionDate)
        }
        return grouped
            .map { (day: $0.key, transactions: $0.value.sorted { $0.transactionDate > $1.transactionDate }) }
            .sorted { $0.day > $1.day }
    }

    private func dayTitle(_ day: Date) -> String {
        if Calendar.current.isDateInToday(day) { return "今天 · \(day.formatted(.dateTime.month().day()))" }
        if Calendar.current.isDateInYesterday(day) { return "昨天 · \(day.formatted(.dateTime.month().day()))" }
        return day.formatted(.dateTime.year().month().day())
    }
}

private enum LedgerFilter: String, CaseIterable, Identifiable {
    case all, pending, posted
    var id: String { rawValue }
    var title: String {
        switch self {
        case .all: "全部"
        case .pending: "等待同步"
        case .posted: "已入账"
        }
    }
    var systemImage: String {
        switch self {
        case .all: "list.bullet"
        case .pending: "clock.arrow.circlepath"
        case .posted: "checkmark.circle"
        }
    }
}

private struct DailyInsightView: View {
    let totalMinorUnits: [String: Int64]
    let diningMinorUnits: [String: Int64]
    let pendingCount: Int

    private var totalText: String {
        totalMinorUnits.keys.sorted().map { code in
            MoneyInput.formatted(minorUnits: totalMinorUnits[code] ?? 0, currencyCode: code)
        }.joined(separator: " · ")
    }

    private var diningSummary: String? {
        guard totalMinorUnits.count == 1,
              let code = totalMinorUnits.keys.first,
              let total = totalMinorUnits[code], total > 0
        else { return nil }
        let ratio = Int((Double(diningMinorUnits[code] ?? 0) / Double(total) * 100).rounded())
        return "餐饮占 \(ratio)%"
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            HStack {
                Label("今日 AI 流水摘要", systemImage: "sparkles")
                    .font(.subheadline.weight(.semibold))
                Spacer()
                if pendingCount > 0 {
                    Text("\(pendingCount) 笔等待电脑")
                        .font(.caption.weight(.semibold))
                        .foregroundStyle(.orange)
                }
            }
            Text(["今日支出 \(totalText.isEmpty ? "0" : totalText)", diningSummary].compactMap { $0 }.joined(separator: " · "))
                .font(.title3.weight(.semibold))
            Text(totalMinorUnits.isEmpty ? "记录今天的第一笔流水后，Vestry 会在这里总结。" : "摘要来自今天保存在本机与已经入账的流水。")
                .font(.caption)
                .foregroundStyle(.secondary)
        }
        .padding(18)
        .background(.background.opacity(0.78), in: .rect(cornerRadius: 24))
    }
}

private struct TransactionLedgerRow: View {
    let transaction: CapturedTransaction

    private var tint: Color {
        transaction.kind == .income ? VestryDesign.success : VestryDesign.cobalt
    }

    var body: some View {
        HStack(spacing: 14) {
            Image(systemName: transaction.categoryPath?.contains("餐饮") == true ? "fork.knife" : transaction.kind.symbol)
                .font(.headline)
                .foregroundStyle(tint)
                .frame(width: 42, height: 42)
                .glassEffect(.regular.tint(tint.opacity(0.12)), in: .circle)

            VStack(alignment: .leading, spacing: 4) {
                Text(transaction.aiMerchant ?? transaction.descriptionText)
                    .font(.body.weight(.semibold))
                    .lineLimit(1)
                Text([transaction.categoryPath, transaction.businessTag].compactMap { $0 }.joined(separator: " · "))
                    .font(.caption)
                    .foregroundStyle(.secondary)
                    .lineLimit(1)
                Text("\(transaction.transactionDate.formatted(.dateTime.hour().minute())) · \(transaction.sourceAccountName)")
                    .font(.caption2)
                    .foregroundStyle(.tertiary)
                    .lineLimit(1)
            }

            Spacer(minLength: 8)

            VStack(alignment: .trailing, spacing: 7) {
                Text(signedAmount)
                    .font(.subheadline.weight(.semibold).monospacedDigit())
                    .foregroundStyle(transaction.kind == .income ? VestryDesign.success : .primary)
                SyncStatusPill(state: transaction.syncState)
            }
        }
        .contentShape(.rect)
    }

    private var signedAmount: String {
        let formatted = MoneyInput.formatted(minorUnits: transaction.amountMinorUnits, currencyCode: transaction.currencyCode)
        switch transaction.kind {
        case .expense: "-\(formatted)"
        case .income: "+\(formatted)"
        case .transfer: formatted
        }
    }
}
