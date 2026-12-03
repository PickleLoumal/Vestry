import SwiftData
import SwiftUI

struct MobileAccountsView: View {
    @Environment(\.modelContext) private var context
    @Environment(SyncCoordinator.self) private var sync
    @Query(sort: \AccountSnapshot.name) private var accounts: [AccountSnapshot]
    @Query private var postings: [LocalPosting]
    @Query private var ledgers: [LedgerSnapshot]
    @State private var editing: AccountSnapshot?
    @State private var showingEditor = false
    @State private var showingCreation = false
    @State private var archiveTarget: AccountSnapshot?
    @State private var errorMessage: String?

    var body: some View {
        NavigationStack {
            let ledger = ledgers.first
            let byAccount = Dictionary(grouping: postings, by: \.accountID)
            List {
                ForEach([false, true], id: \.self) { archived in
                    let group = accounts.filter { $0.isArchived == archived }
                    if !group.isEmpty {
                        Section(archived ? "已归档" : "使用中") {
                            ForEach(group) { account in
                                if let ledger, ledger.isIndependent && !archived {
                                    Button {
                                        editing = account
                                        showingEditor = true
                                    } label: {
                                        accountRow(account, ledger: ledger, postings: byAccount[account.id] ?? [])
                                    }
                                    .buttonStyle(.plain)
                                    .swipeActions {
                                        Button("归档", role: .destructive) { archiveTarget = account }
                                    }
                                } else {
                                    accountRow(account, ledger: ledger, postings: byAccount[account.id] ?? [])
                                }
                            }
                        }
                    }
                }
            }
            .overlay {
                if accounts.isEmpty {
                    ContentUnavailableView {
                        Label("还没有账户", systemImage: "wallet.bifold")
                    } actions: {
                        if ledger == nil && !sync.isBound {
                            Button("创建本机账本") { showingCreation = true }
                        } else if ledger?.isIndependent == true {
                            Button("新增账户") { editing = nil; showingEditor = true }
                        }
                    }
                }
            }
            .navigationTitle("账户")
            .toolbar {
                ToolbarItem { LedgerSettingsButton() }
                if ledger?.isIndependent == true {
                    ToolbarItem {
                        Button("新增账户", systemImage: "plus") { editing = nil; showingEditor = true }
                    }
                }
            }
            .sheet(isPresented: $showingEditor) {
                if let ledger { AccountEditor(account: editing, ledger: ledger) }
            }
            .sheet(isPresented: $showingCreation) { CreateIndependentLedgerView() }
            .confirmationDialog("归档这个账户？", isPresented: Binding(
                get: { archiveTarget != nil }, set: { if !$0 { archiveTarget = nil } }
            ), titleVisibility: .visible, presenting: archiveTarget) { target in
                Button("归档", role: .destructive) {
                    do { try IndependentLedger.archiveAccount(target, context: context) }
                    catch { errorMessage = error.localizedDescription }
                }
            } message: { _ in Text("历史流水和余额会保留。") }
            .alert("无法归档", isPresented: Binding(
                get: { errorMessage != nil }, set: { if !$0 { errorMessage = nil } }
            )) { Button("好") {} } message: { Text(errorMessage ?? "") }
        }
    }

    private func accountRow(_ account: AccountSnapshot, ledger: LedgerSnapshot?, postings: [LocalPosting]) -> some View {
        HStack {
            Label(account.displayName, systemImage: account.symbolName)
            Spacer()
            if let ledger, ledger.isIndependent {
                if let balance = IndependentLedger.balance(account: account, postings: postings, on: .now, ledger: ledger) {
                    MoneyParts(amount: balance, currencyCode: account.currencyCode)
                } else {
                    Text("期初日期未到").font(.caption).foregroundStyle(.secondary)
                }
            } else { Text(account.currencyCode).foregroundStyle(.secondary) }
        }
    }
}

private struct AccountEditor: View {
    let account: AccountSnapshot?
    let ledger: LedgerSnapshot
    @Environment(\.modelContext) private var context
    @Environment(\.dismiss) private var dismiss
    @State private var name: String
    @State private var currency: String
    @State private var hasOpening: Bool
    @State private var opening: String
    @State private var date: Date
    @State private var errorMessage: String?

    init(account: AccountSnapshot?, ledger: LedgerSnapshot) {
        self.account = account
        self.ledger = ledger
        _name = State(initialValue: account?.name ?? "")
        _currency = State(initialValue: account?.currencyCode ?? ledger.reportingCurrency)
        _hasOpening = State(initialValue: account?.openingBalanceCents != nil)
        _opening = State(initialValue: account.flatMap(\.openingBalanceCents).map { MoneyInput.text(from: $0) } ?? "")
        _date = State(initialValue: account?.openingBalanceDate ?? .now)
    }

    var body: some View {
        NavigationStack {
            Form {
                TextField("账户名称", text: $name)
                Picker("币种", selection: $currency) {
                    ForEach(IndependentLedger.currencies, id: \.self) { Text($0) }
                }.disabled(account != nil)
                Section {
                    Toggle("设置期初余额", isOn: $hasOpening)
                    if hasOpening {
                        TextField("金额（\(currency)）", text: $opening).keyboardType(.numbersAndPunctuation)
                        DatePicker("余额日期", selection: $date, displayedComponents: .date)
                    }
                } footer: {
                    if hasOpening { Text("填写该日期结束时的余额。之后日期的流水会计入账户余额。") }
                }
                if let errorMessage { Text(errorMessage).foregroundStyle(.red) }
            }
            .environment(\.timeZone, ledger.calendar.timeZone)
            .navigationTitle(account == nil ? "新增账户" : "编辑账户")
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存") {
                        let cents = hasOpening ? MoneyInput.signedCents(from: opening, currency: currency) : nil
                        guard !hasOpening || cents != nil else {
                            errorMessage = "请输入符合币种精度的期初金额。"; return
                        }
                        do {
                            try IndependentLedger.saveAccount(account, name: name, currency: currency,
                                openingCents: cents, openingDate: hasOpening ? date : nil, context: context)
                            dismiss()
                        } catch { errorMessage = error.localizedDescription }
                    }.disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty)
                }
            }
        }
    }
}
