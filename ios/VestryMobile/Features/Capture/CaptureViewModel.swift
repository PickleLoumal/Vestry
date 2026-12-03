import Foundation
import Observation
import SwiftData

@MainActor
@Observable
final class CaptureViewModel {
    var draft = TransactionDraft()
    var errorMessage: String?
    private(set) var intakeIssues: [String] = []

    // Service entry point only: the existing screen layout is unchanged.
    // The caller reviews this draft before invoking the ordinary save method.
    func prepareFromInput(text: String?, images: [TransactionIntakeService.Image] = [],
                          context: ModelContext, credentials: VestryCredentials) async throws {
        let result = try await TransactionIntakeService.parse(text: text, images: images,
            context: context, credentials: credentials)
        guard let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first else {
            throw SyncCoordinator.SyncFailure.rejected("请先同步电脑账本")
        }
        draft = try result.draft(timezone: ledger.timezone)
        intakeIssues = result.issues
    }

    init(transaction: CapturedTransaction? = nil) {
        guard let transaction else { return }
        draft = TransactionDraft(
            kind: transaction.kind,
            amountText: MoneyInput.editingText(from: transaction.amountMinorUnits),
            currencyCode: transaction.currencyCode,
            descriptionText: transaction.descriptionText,
            transactionDate: transaction.transactionDate,
            sourceAccountID: transaction.sourceAccountID,
            destinationAccountID: transaction.destinationAccountID,
            categoryID: transaction.categoryID,
            businessTag: transaction.businessTag,
            additionalTags: transaction.additionalTags
        )
    }

    func prepare(accounts: [AccountSnapshot]) {
        guard draft.sourceAccountID == nil, let first = accounts.first else { return }
        selectAccount(first)
    }

    func selectKind(_ kind: TransactionKind, accounts: [AccountSnapshot]) {
        draft.kind = kind
        draft.categoryID = nil
        draft.destinationAccountID = nil
        draft.businessTag = nil
        draft.additionalTags = []
        if draft.sourceAccountID == nil { prepare(accounts: accounts) }
    }

    func selectAccount(_ account: AccountSnapshot) {
        draft.sourceAccountID = account.id
        draft.currencyCode = account.currencyCode
    }

    func save(
        transaction editingTransaction: CapturedTransaction? = nil,
        context: ModelContext,
        accounts: [AccountSnapshot],
        categories: [CategorySnapshot]
    ) throws -> CapturedTransaction {
        guard editingTransaction?.remoteReadOnly != true else {
            throw SyncCoordinator.SyncFailure.rejected("此流水包含手机暂不支持的精度或业务类型，请在电脑处理")
        }
        guard let amount = draft.amountMinorUnits,
              let sourceAccountID = draft.sourceAccountID,
              let account = accounts.first(where: { $0.id == sourceAccountID && !$0.isArchived })
        else { throw ValidationFailure.missingRequiredFields }
        guard draft.isValid, account.currencyCode == draft.currencyCode.uppercased() else {
            throw ValidationFailure.missingRequiredFields
        }
        if let categoryID = draft.categoryID, draft.kind != .transfer {
            guard categories.contains(where: { $0.id == categoryID && !$0.isArchived && $0.kind == draft.kind }) else {
                throw SyncCoordinator.SyncFailure.rejected("请选择此类流水的有效分类")
            }
        }
        if draft.kind == .transfer {
            guard let destination = accounts.first(where: { $0.id == draft.destinationAccountID && !$0.isArchived }),
                  destination.currencyCode == account.currencyCode else {
                throw ValidationFailure.missingDestinationAccount
            }
            if draft.destinationAccountID == sourceAccountID {
                throw ValidationFailure.sameTransferAccount
            }
        }

        let ledger = try context.fetch(FetchDescriptor<LedgerSnapshot>()).first
        if ledger?.isIndependent == true && account.currencyCode == "JPY" && amount % 100 != 0 {
            throw SyncCoordinator.SyncFailure.rejected("日元金额必须是整数")
        }
        let category = categories.first { $0.id == draft.categoryID }
        let destination = accounts.first { $0.id == draft.destinationAccountID }
        let description = draft.descriptionText.trimmingCharacters(in: .whitespacesAndNewlines)
        let transaction: CapturedTransaction

        if let editingTransaction {
            transaction = editingTransaction
            transaction.kind = draft.kind
            transaction.amountMinorUnits = amount
            transaction.remoteAmountDecimal = nil
            transaction.currencyCode = draft.currencyCode.uppercased()
            transaction.descriptionText = description
            transaction.transactionDate = draft.transactionDate
            transaction.sourceAccountID = account.id
            transaction.sourceAccountName = account.displayName
            transaction.destinationAccountID = draft.kind == .transfer ? destination?.id : nil
            transaction.destinationAccountName = draft.kind == .transfer ? destination?.displayName : nil
            transaction.categoryID = draft.kind == .transfer ? nil : category?.id
            transaction.categoryPath = draft.kind == .transfer ? nil : category?.fullPath
            transaction.businessTag = draft.kind == .transfer ? nil : draft.businessTag
            transaction.markChanged()
        } else {
            transaction = CapturedTransaction(
                kind: draft.kind,
                amountMinorUnits: amount,
                currencyCode: draft.currencyCode,
                descriptionText: description,
                transactionDate: draft.transactionDate,
                sourceAccountID: account.id,
                sourceAccountName: account.displayName,
                destinationAccountID: destination?.id,
                destinationAccountName: destination?.displayName,
                categoryID: draft.kind == .transfer ? nil : category?.id,
                categoryPath: draft.kind == .transfer ? nil : category?.fullPath,
                businessTag: draft.kind == .transfer ? nil : draft.businessTag,
                syncState: .queued
            )
            context.insert(transaction)
        }

        transaction.additionalTags = draft.kind == .transfer ? [] : draft.additionalTags

        do {
            if ledger?.isIndependent == true {
                transaction.syncState = .local
                try IndependentLedger.replacePostings(for: transaction, context: context)
            }
            try context.save()
        } catch {
            context.rollback()
            throw error
        }
        if editingTransaction == nil {
            reset(keeping: account)
        }
        return transaction
    }

    func reset(keeping account: AccountSnapshot) {
        let kind = draft.kind
        draft = TransactionDraft(
            kind: kind,
            currencyCode: account.currencyCode,
            sourceAccountID: account.id
        )
        errorMessage = nil
        intakeIssues = []
    }

    enum ValidationFailure: LocalizedError {
        case missingRequiredFields
        case missingDestinationAccount
        case sameTransferAccount

        var errorDescription: String? {
            switch self {
            case .missingRequiredFields: "请输入金额、描述并选择账户。"
            case .missingDestinationAccount: "请选择转入账户。"
            case .sameTransferAccount: "转出与转入账户不能相同。"
            }
        }
    }
}
