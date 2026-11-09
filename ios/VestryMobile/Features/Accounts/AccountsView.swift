import SwiftData
import SwiftUI

struct AccountsView: View {
    @Query(sort: \AccountSnapshot.sortOrder) private var accounts: [AccountSnapshot]
    @Query private var postings: [LocalPosting]
    @Query private var ledgers: [LedgerSnapshot]
    @State private var adding = false
    @State private var editing: AccountSnapshot?
    @State private var showArchived = false

    private var visible: [AccountSnapshot] {
        accounts.filter { !$0.id.hasPrefix("preview-") && (showArchived || !$0.isArchived) }
    }

    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(alignment: .leading, spacing: 24) {
                    if let ledger = ledgers.first {
                        ForEach(Array(Set(visible.map(\.currencyCode))).sorted(), id: \.self) { currency in
                            let values = visible.filter { $0.currencyCode == currency }
                            FinanceCard {
                                VStack(alignment: .leading, spacing: 18) {
                                    Text(currency).font(.caption.weight(.semibold)).foregroundStyle(.secondary)
                                    ForEach(values) { account in
                                        Button { editing = account } label: {
                                            accountRow(account, ledger: ledger)
                                        }.buttonStyle(.plain)
                                        if account.id != values.last?.id { Divider().padding(.leading, 52) }
                                    }
                                }
                            }
                        }
                    }
                    if visible.isEmpty {
                        ContentUnavailableView {
                            Label("账户", systemImage: "wallet.bifold")
                        } actions: {
                            if ledgers.first?.isIndependent == true {
                                Button("添加账户", systemImage: "plus") { adding = true }.buttonStyle(.borderedProminent)
                            }
                        }.padding(.top, 70)
                    }
                    if accounts.contains(where: \.isArchived) {
                        Toggle("已归档", isOn: $showArchived).font(.subheadline).padding(.horizontal, 4)
                    }
                }.padding(20).frame(maxWidth: 720)
                    .frame(maxWidth: .infinity)
            }
            .background(VestryDesign.canvas)
            .navigationTitle("账户")
            .toolbar {
                ToolbarItem(placement: .topBarLeading) { MobileSettingsButton() }
                ToolbarItem(placement: .topBarTrailing) {
                    Button("添加账户", systemImage: "plus") { adding = true }
                        .disabled(ledgers.first?.isIndependent != true)
                }
            }
            .sheet(isPresented: $adding) { AccountEditor() }
            .sheet(item: $editing) { AccountEditor(account: $0) }
        }
    }

    private func accountRow(_ account: AccountSnapshot, ledger: LedgerSnapshot) -> some View {
        HStack(spacing: 14) {
            Image(systemName: account.symbolName)
                .font(.system(size: 20, weight: .regular))
                .frame(width: 40, height: 44)
                .foregroundStyle(VestryDesign.accent)
            VStack(alignment: .leading, spacing: 7) {
                Text(account.displayName).font(.subheadline.weight(.medium))
                Text(account.isArchived ? "已归档" : account.accountType == "liability" ? "信用账户" : "资产账户")
                    .font(.caption).foregroundStyle(.secondary)
            }
            Spacer(minLength: 12)
            FinanceAmount(amount: LocalLedgerService.balance(account, postings: postings, ledger: ledger), currency: account.currencyCode)
        }.padding(.vertical, 5).contentShape(.rect)
    }
}

struct AccountEditor: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.modelContext) private var context
    @Query private var ledgers: [LedgerSnapshot]
    let account: AccountSnapshot?
    @State private var name: String
    @State private var currency: String
    @State private var type: String
    @State private var opening: String
    @State private var dated: Bool
    @State private var asOf: Date
    @State private var error: String?

    init(account: AccountSnapshot? = nil) {
        self.account = account
        _name = State(initialValue: account?.name ?? "")
        _currency = State(initialValue: account?.currencyCode ?? "HKD")
        _type = State(initialValue: account?.accountType ?? "asset")
        _opening = State(initialValue: account?.openingBalanceText ?? "0")
        _dated = State(initialValue: account?.openingBalanceAsOf != nil)
        _asOf = State(initialValue: account?.openingBalanceAsOf ?? Calendar.current.date(byAdding: .day, value: -1, to: .now)!)
    }

    var body: some View {
        NavigationStack {
            Form {
                Section {
                    TextField("账户名称", text: $name).textInputAutocapitalization(.words)
                    Picker("类型", selection: $type) {
                        Text("资产").tag("asset")
                        Text("信用卡 / 负债").tag("liability")
                    }
                    Picker("币种", selection: $currency) {
                        ForEach(LocalLedgerService.currencies, id: \.self) { Text($0).tag($0) }
                    }
                }
                Section {
                    HStack {
                        Text(type == "liability" ? "期初余额（欠款为负）" : "期初余额")
                        Spacer()
                        TextField("0", text: $opening).multilineTextAlignment(.trailing)
                            .keyboardType(.numbersAndPunctuation)
                    }
                    Toggle("余额日期", isOn: $dated)
                    if dated { DatePicker("截至", selection: $asOf, displayedComponents: .date) }
                }
                if let account, ledgers.first?.isIndependent == true {
                    Section {
                        Button(account.isArchived ? "恢复账户" : "归档账户") {
                            do {
                                account.isArchived.toggle()
                                try context.save()
                                dismiss()
                            } catch { context.rollback(); self.error = error.localizedDescription }
                        }.foregroundStyle(account.isArchived ? Color.primary : .red)
                    }
                }
                if let error { Section { InlineFailure(message: error) } }
            }
            .disabled(ledgers.first?.isIndependent != true)
            .navigationTitle(account == nil ? "添加账户" : "编辑账户")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) { Button("取消") { dismiss() } }
                ToolbarItem(placement: .confirmationAction) {
                    Button("保存", action: save).disabled(name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || ledgers.first?.isIndependent != true)
                }
            }
        }
    }

    private func save() {
        do {
            try LocalLedgerService.saveAccount(account, name: name, currency: currency, type: type,
                opening: opening, asOf: dated ? asOf : nil, context: context)
            dismiss()
        } catch { self.error = error.localizedDescription }
    }
}
