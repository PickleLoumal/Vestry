import Foundation

struct AssetBreakdownItem: Decodable {
    let type: String
    let amount: Double
    let percentage: Double
}

struct FinancialStructure: Decodable {
    let liquidityRatio: Double?
    let debtToAssetRatio: Double?
}

struct NetWorthResponse: Decodable {
    let totalAssets: Double
    let totalLiabilities: Double
    let netWorth: Double
    let assetsBreakdown: [AssetBreakdownItem]
    let financialStructure: FinancialStructure
    let baseCurrency: String
}

struct CashFlowItem: Decodable {
    let month: String
    let income: Double
    let expense: Double
    let netCashFlow: Double
}
