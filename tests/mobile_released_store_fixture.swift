// Compiled against the tagged release to exercise an on-disk schema upgrade.
import Foundation
import SwiftData

@main
struct MobileReleasedStoreFixture {
    @MainActor
    static func main() throws {
        let url = URL(fileURLWithPath: CommandLine.arguments[1])
        let schema = Schema([CapturedTransaction.self, AccountSnapshot.self, CategorySnapshot.self,
                             TagSnapshot.self, LedgerSnapshot.self])
        let db = try ModelContainer(for: schema, configurations: [ModelConfiguration(url: url)])
        let context = db.mainContext
        context.insert(LedgerSnapshot(id: "desktop", name: "Computer", reportingCurrency: "HKD", timezone: "UTC",
            revision: 17, currenciesJSON: Data("[]".utf8)))
        context.insert(AccountSnapshot(id: "account", name: "Existing", currencyCode: "HKD", symbolName: "banknote"))
        let row = CapturedTransaction(kind: .income, amountMinorUnits: 101, currencyCode: "HKD",
            descriptionText: "Pending", transactionDate: .now, sourceAccountID: "account", sourceAccountName: "Existing")
        row.pendingOperationData = Data("frozen request".utf8)
        context.insert(row)
        try context.save()
    }
}
