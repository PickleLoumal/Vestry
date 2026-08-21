import Foundation
import Observation
import SwiftData

@MainActor
@Observable
final class CaptureViewModel {
    var draft = TransactionDraft()
    var analysis: BookkeepingAnalysis?
    var isAnalyzing = false
    var errorMessage: String?

    private var analysisTask: Task<Void, Never>?

    deinit {
        analysisTask?.cancel()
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
        analysis = nil
        if draft.sourceAccountID == nil { prepare(accounts: accounts) }
    }

    func selectAccount(_ account: AccountSnapshot) {
        draft.sourceAccountID = account.id
        draft.currencyCode = account.currencyCode
    }

    func scheduleAnalysis(
        accounts: [AccountSnapshot],
        categories: [CategorySnapshot],
        recent: [CapturedTransaction]
    ) {
        analysisTask?.cancel()
        let snapshot = draft
        guard snapshot.amountMinorUnits != nil,
              snapshot.descriptionText.trimmingCharacters(in: .whitespacesAndNewlines).count >= 2
        else {
            analysis = nil
            isAnalyzing = false
            return
        }

        isAnalyzing = true
        analysisTask = Task {
            try? await Task.sleep(for: .milliseconds(450))
            guard !Task.isCancelled else { return }
            let result = await BookkeepingAnalysisService.shared.analyze(
                draft: snapshot,
                accounts: accounts,
                categories: categories,
                recent: recent
            )
            guard !Task.isCancelled else { return }
            analysis = result
            isAnalyzing = false
        }
    }

    func acceptAnalysis() {
        guard let analysis else { return }
        if let accountID = analysis.suggestedAccountID {
            draft.sourceAccountID = accountID
        }
        if draft.kind != .transfer {
            if let categoryID = analysis.suggestedCategoryID {
                draft.categoryID = categoryID
            }
            if let suggestedTag = analysis.suggestedTag,
               BusinessTag(rawValue: suggestedTag) != nil
            {
                draft.businessTag = suggestedTag
            }
        }
    }

    func save(
        context: ModelContext,
        accounts: [AccountSnapshot],
        categories: [CategorySnapshot]
    ) throws -> CapturedTransaction {
        guard let amount = draft.amountMinorUnits,
              let sourceAccountID = draft.sourceAccountID,
              let account = accounts.first(where: { $0.id == sourceAccountID })
        else { throw ValidationFailure.missingRequiredFields }
        if draft.kind == .transfer {
            guard draft.destinationAccountID != nil else {
                throw ValidationFailure.missingDestinationAccount
            }
            if draft.destinationAccountID == sourceAccountID {
                throw ValidationFailure.sameTransferAccount
            }
        }

        let category = categories.first { $0.id == draft.categoryID }
        let destination = accounts.first { $0.id == draft.destinationAccountID }
        let transaction = CapturedTransaction(
            kind: draft.kind,
            amountMinorUnits: amount,
            currencyCode: draft.currencyCode,
            descriptionText: draft.descriptionText.trimmingCharacters(in: .whitespacesAndNewlines),
            transactionDate: draft.transactionDate,
            sourceAccountID: account.id,
            sourceAccountName: account.displayName,
            destinationAccountID: destination?.id,
            destinationAccountName: destination?.displayName,
            categoryID: draft.kind == .transfer ? nil : (category?.id ?? analysis?.suggestedCategoryID),
            categoryPath: draft.kind == .transfer ? nil : (category?.fullPath ?? analysis?.suggestedCategoryPath),
            businessTag: draft.kind == .transfer ? nil : (draft.businessTag ?? analysis?.suggestedTag),
            note: draft.note,
            receiptImageData: draft.receiptImageData,
            receiptFilename: draft.receiptFilename,
            aiSummary: analysis?.summary,
            aiMerchant: analysis?.merchant,
            aiConfidence: analysis?.confidence,
            duplicateRisk: analysis?.duplicateRisk ?? false,
            syncState: .queued
        )
        context.insert(transaction)
        try context.save()
        reset(keeping: account)
        return transaction
    }

    func reset(keeping account: AccountSnapshot) {
        let kind = draft.kind
        draft = TransactionDraft(
            kind: kind,
            currencyCode: account.currencyCode,
            sourceAccountID: account.id
        )
        analysis = nil
        errorMessage = nil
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
