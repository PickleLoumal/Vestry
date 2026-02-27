import SwiftUI

struct TransactionRow: View {
    let transaction: TransactionResponse
    
    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 4) {
                Text(transaction.description ?? "Untitled Transaction")
                    .font(.headline)
                    .foregroundColor(VestryTheme.foreground)
                
                Text(transaction.date)
                    .font(.caption)
                    .foregroundColor(VestryTheme.secondaryForeground)
            }
            
            Spacer()
            
            Text(formatAmount(transaction.amount, type: transaction.type))
                .font(.system(.body, design: .monospaced))
                .fontWeight(.bold)
                .foregroundColor(amountColor(type: transaction.type))
        }
        .padding(.vertical, 8)
    }
    
    private func formatAmount(_ amount: Decimal, type: String) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .currency
        formatter.currencySymbol = "" // Handled by parent or default
        
        let prefix = type == "expense" ? "-" : (type == "income" ? "+" : "")
        return "\(prefix)\(amount)"
    }
    
    private func amountColor(type: String) -> Color {
        switch type {
        case "income": return VestryTheme.trendUp
        case "expense": return VestryTheme.trendDown
        default: return VestryTheme.foreground
        }
    }
}
