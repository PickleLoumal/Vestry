import SwiftData
import SwiftUI

struct BudgetsView: View {
    @Environment(\.modelContext) private var context
    @Query private var budgets: [MonthlyBudget]
    @Query private var transactions: [CapturedTransaction]
    @Query private var ledgers: [LedgerSnapshot]
    @Query(sort: \CategorySnapshot.sortOrder) private var categories: [CategorySnapshot]
    @State private var month = Date.now
    @State private var editing: BudgetSelection?
    @State private var addingCategory = false
    @State private var error: String?

    var body: some View {
        NavigationStack {
            ScrollView {
                if let ledger = ledgers.first {
                    let monthKey = LocalLedgerService.monthKey(month, ledger: ledger)
                    let current = budgets.filter { $0.ledgerID == ledger.id && $0.month == monthKey }
                    VStack(alignment: .leading, spacing: 24) {
                        monthControl(ledger: ledger)
                        if let total = current.first(where: { $0.categoryID == nil }) {
                            budgetCard(total, ledger: ledger, prominent: true)
                        } else {
                            Button { editing = .init(categoryID: nil, amount: "") } label: {
                                FinanceCard {
                                    HStack {
                                        Label("设置月度预算", systemImage: "plus.circle")
                                        Spacer()
                                        Image(systemName: "chevron.right").font(.caption)
                                    }.padding(.vertical, 24)
                                }
                            }.buttonStyle(.plain).disabled(!ledger.isIndependent)
                        }
                        HStack {
                            Text("分类预算").font(.headline)
                            Spacer()
                            Button("添加", systemImage: "plus") { addingCategory = true }
                                .font(.subheadline).disabled(!ledger.isIndependent)
                        }
                        ForEach(current.filter { $0.categoryID != nil }) { budget in
                            budgetCard(budget, ledger: ledger, prominent: false)
                        }
                        if let error { InlineFailure(message: error) }
                    }.padding(20).frame(maxWidth: 720).frame(maxWidth: .infinity)
                }
            }
            .background(VestryDesign.canvas)
            .navigationTitle("预算")
            .toolbar { ToolbarItem(placement: .topBarLeading) { MobileSettingsButton() } }
            .sheet(item: $editing) { selection in
                if let ledger = ledgers.first {
                    BudgetEditor(selection: selection, month: LocalLedgerService.monthKey(month, ledger: ledger),
                        currency: ledger.reportingCurrency)
                }
            }
            .confirmationDialog("分类预算", isPresented: $addingCategory, titleVisibility: .visible) {
                ForEach(categories.filter { $0.kind == .expense && !$0.isArchived && !$0.id.hasPrefix("preview-") }) { category in
                    Button(category.fullPath) { editing = .init(categoryID: category.id, amount: "") }
                }
            }
        }
    }

    private func monthControl(ledger: LedgerSnapshot) -> some View {
        HStack {
            Button("上个月", systemImage: "chevron.left") { shift(-1, ledger: ledger) }.labelStyle(.iconOnly).frame(width: 44, height: 44)
            Spacer()
            Text(LocalLedgerService.monthKey(month, ledger: ledger)).font(.headline).monospacedDigit()
            Spacer()
            Button("下个月", systemImage: "chevron.right") { shift(1, ledger: ledger) }.labelStyle(.iconOnly).frame(width: 44, height: 44)
        }
    }

    private func shift(_ value: Int, ledger: LedgerSnapshot) {
        month = LocalLedgerService.calendar(ledger).date(byAdding: .month, value: value, to: month) ?? month
    }

    private func budgetCard(_ budget: MonthlyBudget, ledger: LedgerSnapshot, prominent: Bool) -> some View {
        let spending = LocalLedgerService.spending(month: budget.month, categoryID: budget.categoryID,
            transactions: transactions, categories: categories, ledger: ledger)
        let progress = NSDecimalNumber(decimal: spending.amount / budget.amount).doubleValue
        return Button {
            editing = .init(categoryID: budget.categoryID, amount: budget.amountText)
        } label: {
            FinanceCard {
                VStack(alignment: .leading, spacing: 20) {
                    HStack(alignment: .top) {
                        VStack(alignment: .leading, spacing: 10) {
                            Text(prominent ? "本月剩余" : categories.first { $0.id == budget.categoryID }?.fullPath ?? "分类")
                                .font(.subheadline).foregroundStyle(.secondary)
                            FinanceAmount(amount: budget.amount - spending.amount, currency: budget.currencyCode, prominent: prominent)
                        }
                        Spacer(minLength: 8)
                        if prominent {
                            ZStack {
                                Circle().stroke(VestryDesign.accent.opacity(0.08), lineWidth: 7)
                                Circle().trim(from: 0, to: min(1, max(0, progress)))
                                    .stroke(progress > 1 ? Color.orange : VestryDesign.accent,
                                        style: StrokeStyle(lineWidth: 7, lineCap: .round))
                                    .rotationEffect(.degrees(-90))
                                Text("\(Int(min(progress * 100, 9999)))%")
                                    .font(.caption.weight(.medium)).monospacedDigit()
                            }.frame(width: 64, height: 64).accessibilityLabel("已用 \(Int(min(progress * 100, 9999)))%")
                        }
                    }
                    if !prominent {
                        ProgressView(value: min(1, max(0, progress)))
                            .tint(progress > 1 ? .orange : VestryDesign.accent)
                    }
                    HStack {
                        VStack(alignment: .leading, spacing: 5) {
                            Text("已用").font(.caption).foregroundStyle(.secondary)
                            FinanceAmount(amount: spending.amount, currency: budget.currencyCode)
                        }
                        Spacer()
                        VStack(alignment: .trailing, spacing: 5) {
                            Text("预算").font(.caption).foregroundStyle(.secondary)
                            FinanceAmount(amount: budget.amount, currency: budget.currencyCode)
                        }
                    }
                    if !spending.excludedCurrencies.isEmpty {
                        Text("未折算：\(spending.excludedCurrencies.sorted().joined(separator: "、"))")
                            .font(.caption).foregroundStyle(.secondary)
                    }
                }
            }
        }.buttonStyle(.plain).disabled(!ledger.isIndependent)
    }
}

struct BudgetSelection: Identifiable {
    var id: String { categoryID ?? "total" }
    let categoryID: String?
    let amount: String
}

private struct BudgetEditor: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var context
    let selection: BudgetSelection
    let month: String
    let currency: String
    @State private var amount = ""
    @State private var error: String?

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    HStack {
                        Text(currency).foregroundStyle(.secondary)
                        TextField("金额", text: $amount).keyboardType(.decimalPad).monospacedDigit()
                    }
                }
                if let error { InlineFailure(message: error) }
                if !selection.amount.isEmpty {
                    Button("删除预算", role: .destructive) {
                        do {
                            if let ledger = try LocalLedgerService.ledger(in: context) {
                                let key = "\(ledger.id):\(month):\(selection.categoryID ?? "total")"
                                let values = try context.fetch(FetchDescriptor<MonthlyBudget>(predicate: #Predicate { $0.id == key }))
                                values.forEach(context.delete)
                                try context.save()
                            }
                            dismiss()
                        } catch { context.rollback(); self.error = error.localizedDescription }
                    }
                }
            }
            .navigationTitle(month).navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        do {
                            try LocalLedgerService.saveBudget(month: month, categoryID: selection.categoryID, amount: amount, context: context)
                            dismiss()
                        } catch { self.error = error.localizedDescription }
                    }.disabled(amount.isEmpty)
                }
            }.onAppear { amount = selection.amount }
        }.presentationDetents([.medium, .large])
    }
}
