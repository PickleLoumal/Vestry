import SwiftData
import SwiftUI

struct LedgerView: View {
    @ObserveInjection private var inject
    @Environment(\.modelContext) private var modelContext
    @Environment(SyncCoordinator.self) private var syncCoordinator
    @Query(sort: \CapturedTransaction.transactionDate, order: .reverse) private var allTransactions: [CapturedTransaction]

    @State private var selectedFilter: LedgerFilter = .all
    @State private var capturePresentation: CapturePresentation?

    private var transactions: [CapturedTransaction] {
        allTransactions.filter { transaction in
            guard !transaction.isTombstoned else { return false }
            let matchesFilter = switch selectedFilter {
            case .all: true
            case .pending: transaction.syncState != .posted
            case .posted: transaction.syncState == .posted
            }
            return matchesFilter
        }
    }

    var body: some View {
        NavigationStack {
            ZStack {
                VestryCanvas()
                VStack(spacing: 0) {
                    VestryPageHeader("我的流水") {
                        ledgerActions
                    }
                    filterBar
                    ledgerContent
                }
            }
            .toolbar(.hidden, for: .navigationBar)
            .sheet(item: $capturePresentation) { presentation in
                CaptureView(transaction: presentation.transaction)
                    .presentationDetents([.large])
                    .presentationDragIndicator(.visible)
            }
        }
        .enableInjection()
    }

    @ViewBuilder
    private var ledgerContent: some View {
        if transactions.isEmpty {
            ContentUnavailableView(
                "还没有流水",
                systemImage: "tray",
                description: Text("保存第一笔日常流水后，它会出现在这里。")
            )
        } else {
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
                await syncCoordinator.synchronize(context: modelContext)
            }
        }
    }

    private var ledgerActions: some View {
        Button {
            capturePresentation = .create
        } label: {
            Image(systemName: "square.and.pencil")
                .font(.body.weight(.medium))
                .imageScale(.medium)
                .frame(width: 44, height: 44)
        }
        .buttonStyle(.plain)
        .foregroundStyle(VestryDesign.accent)
        .glassEffect(.regular.interactive(), in: .circle)
        .accessibilityLabel("新增流水")
    }

    private var filterBar: some View {
        HStack {
            HStack(spacing: 8) {
                ForEach(LedgerFilter.allCases) { filter in
                    Button {
                        selectedFilter = filter
                    } label: {
                        HStack(spacing: 6) {
                            Image(systemName: filter.systemImage)
                                .imageScale(.medium)
                                .foregroundStyle(filter.tint)
                            Text(filter.title)
                                .foregroundStyle(.primary)
                        }
                        .font(.footnote.weight(.medium))
                        .padding(.horizontal, 10)
                        .frame(height: 32)
                    }
                    .buttonStyle(.plain)
                    .modifier(
                        SelectedFilterPill(
                            isSelected: selectedFilter == filter,
                            tint: filter.glassTint
                        )
                    )
                    .accessibilityAddTraits(selectedFilter == filter ? .isSelected : [])
                }
            }

            Spacer(minLength: 0)
        }
        .padding(.horizontal, 20)
        .padding(.top, 4)
        .padding(.bottom, 10)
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
        let formatter = RelativeDateTimeFormatter()
        formatter.dateTimeStyle = .named
        formatter.unitsStyle = .full
        let title = formatter.localizedString(
            for: Calendar.current.startOfDay(for: day),
            relativeTo: Calendar.current.startOfDay(for: .now)
        )
        guard let firstCharacter = title.first else { return title }
        return String(firstCharacter).uppercased(with: .current) + String(title.dropFirst())
    }
}

private struct SelectedFilterPill: ViewModifier {
    let isSelected: Bool
    let tint: Color?

    @ViewBuilder
    func body(content: Content) -> some View {
        if isSelected {
            content.glassEffect(
                .regular.tint(tint).interactive(),
                in: .capsule
            )
        } else {
            content
        }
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
    var systemImage: String {
        switch self {
        case .all: "line.3.horizontal.decrease.circle"
        case .pending: "clock.arrow.circlepath"
        case .posted: "checkmark.circle.fill"
        }
    }
    var tint: Color {
        switch self {
        case .all: .primary
        case .pending: VestryDesign.warning
        case .posted: VestryDesign.success
        }
    }
    var glassTint: Color? {
        switch self {
        case .all: nil
        case .pending: VestryDesign.warning.opacity(0.12)
        case .posted: VestryDesign.success.opacity(0.12)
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
                minorUnits: transaction.amountMinorUnits,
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
