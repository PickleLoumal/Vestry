import SwiftData
import SwiftUI

struct MobileBudgetsView: View {
    let ledger: LedgerSnapshot
    @Environment(\.modelContext) private var context
    @Query private var budgets: [MonthlyBudget]
    @Query private var transactions: [CapturedTransaction]
    @Query(sort: \CategorySnapshot.fullPath) private var categories: [CategorySnapshot]
    @State private var date = Date.now
    @State private var editing = false
    @State private var categoryID: String?
    @State private var amount = ""
    @State private var errorMessage: String?

    private var month: String { ledger.monthKey(date) }
    private var currentBudgets: [MonthlyBudget] { budgets.filter { $0.month == month } }

    var body: some View {
        NavigationStack {
            List {
                Section {
                    HStack {
                        Button("上个月", systemImage: "chevron.left") { moveMonth(-1) }
                        Spacer()
                        Text(month).monospacedDigit()
                        Spacer()
                        Button("下个月", systemImage: "chevron.right") { moveMonth(1) }
                    }
                    .labelStyle(.iconOnly)
                    .buttonStyle(.borderless)
                }
                Section("月度预算") {
                    budgetRow(category: nil, title: "全部支出")
                }
                Section("分类预算") {
                    ForEach(currentBudgets.filter { $0.categoryID != nil }.sorted { title($0.categoryID) < title($1.categoryID) }) { budget in
                        budgetRow(category: budget.categoryID, title: title(budget.categoryID))
                    }
                    Button("设置分类预算", systemImage: "plus") {
                        if let first = categories.first(where: { !$0.isArchived && $0.kind == .expense }) {
                            openBudget(first.id)
                        }
                    }.disabled(!categories.contains { !$0.isArchived && $0.kind == .expense })
                }
            }
            .navigationTitle("预算")
            .toolbar { ToolbarItem { LedgerSettingsButton() } }
            .sheet(isPresented: $editing) { editor }
        }
    }

    private func title(_ id: String?) -> String {
        categories.first { $0.id == id }?.fullPath ?? "已归档分类"
    }

    private func moveMonth(_ step: Int) {
        if let first = ledger.calendar.dateInterval(of: .month, for: date)?.start,
           let next = ledger.calendar.date(byAdding: .month, value: step, to: first) {
            date = next
        }
    }

    private func budgetRow(category: String?, title: String) -> some View {
        let snapshot = IndependentLedger.spending(month: month, categoryID: category, transactions: transactions, ledger: ledger)
        let budget = currentBudgets.first { $0.categoryID == category }
        return VStack(alignment: .leading, spacing: 8) {
            HStack {
                Text(title)
                Spacer()
                if category == nil || categories.contains(where: { $0.id == category && !$0.isArchived }) {
                    Button(budget == nil ? "设置" : "编辑") { openBudget(category) }
                        .buttonStyle(.borderless)
                }
            }
            LabeledContent("已支出") { MoneyParts(amount: snapshot.amount, currencyCode: ledger.reportingCurrency) }
            if let budget {
                let limit = Decimal(budget.limitCents) / 100
                LabeledContent("预算") { MoneyParts(amount: limit, currencyCode: ledger.reportingCurrency) }
                LabeledContent("剩余") { MoneyParts(amount: limit - snapshot.amount, currencyCode: ledger.reportingCurrency) }
            }
            if !snapshot.excludedCurrencies.isEmpty {
                Text("未折算币种：\(snapshot.excludedCurrencies.joined(separator: "、"))")
                    .font(.footnote).foregroundStyle(.secondary)
            }
        }.padding(.vertical, 4)
    }

    private func openBudget(_ id: String?) {
        categoryID = id
        loadAmount(id)
        errorMessage = nil
        editing = true
    }

    private func loadAmount(_ id: String?) {
        amount = currentBudgets.first { $0.categoryID == id }.map { MoneyInput.text(from: $0.limitCents) } ?? ""
    }

    private var editor: some View {
        NavigationStack {
            Form {
                if categoryID != nil {
                    Picker("分类", selection: $categoryID) {
                        ForEach(categories.filter { !$0.isArchived && $0.kind == .expense }) { category in
                            Text(category.fullPath).tag(Optional(category.id))
                        }
                    }.onChange(of: categoryID) { _, id in loadAmount(id) }
                }
                TextField("预算金额（\(ledger.reportingCurrency)）", text: $amount).keyboardType(.decimalPad)
                if let errorMessage { Text(errorMessage).foregroundStyle(.red) }
            }
            .navigationTitle("\(month) 预算")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { editing = false } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        guard let cents = MoneyInput.signedCents(from: amount, currency: ledger.reportingCurrency), cents >= 0 else {
                            errorMessage = "请输入符合币种精度的非负金额。"; return
                        }
                        do {
                            try IndependentLedger.saveBudget(for: date, categoryID: categoryID, limitCents: cents, context: context)
                            editing = false
                        } catch { errorMessage = error.localizedDescription }
                    }
                }
            }
        }
    }
}
