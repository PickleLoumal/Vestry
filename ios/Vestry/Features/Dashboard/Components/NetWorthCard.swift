import SwiftUI

struct NetWorthCard: View {
    let netWorth: NetWorthResponse
    
    var body: some View {
        VStack(alignment: .leading, spacing: 16) {
            HStack {
                Text("Total Net Worth")
                    .font(.subheadline)
                    .foregroundColor(VestryTheme.secondaryForeground)
                Spacer()
                Text(netWorth.baseCurrency)
                    .font(.caption)
                    .foregroundColor(VestryTheme.secondaryForeground)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(VestryTheme.zinc800)
                    .cornerRadius(4)
            }
            
            Text(formatCurrency(netWorth.netWorth))
                .font(.system(size: 34, weight: .bold, design: .monospaced))
                .foregroundColor(VestryTheme.foreground)
            
            HStack(spacing: 20) {
                VStack(alignment: .leading) {
                    Text("Assets")
                        .font(.caption)
                        .foregroundColor(VestryTheme.secondaryForeground)
                    Text(formatCurrency(netWorth.totalAssets))
                        .font(.subheadline)
                        .monospacedDigit()
                        .foregroundColor(VestryTheme.trendUp)
                }
                
                VStack(alignment: .leading) {
                    Text("Liabilities")
                        .font(.caption)
                        .foregroundColor(VestryTheme.secondaryForeground)
                    Text(formatCurrency(netWorth.totalLiabilities))
                        .font(.subheadline)
                        .monospacedDigit()
                        .foregroundColor(VestryTheme.trendDown)
                }
            }
            
            AssetBreakdownBar(items: netWorth.assetsBreakdown)
        }
        .padding()
        .background(VestryTheme.zinc900)
        .cornerRadius(16)
        .overlay(
            RoundedRectangle(cornerRadius: 16)
                .stroke(VestryTheme.zinc800, lineWidth: 1)
        )
    }
    
    private func formatCurrency(_ value: Double) -> String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.maximumFractionDigits = 0
        return formatter.string(from: NSNumber(value: value)) ?? "0"
    }
}

struct AssetBreakdownBar: View {
    let items: [AssetBreakdownItem]
    
    var body: some View {
        HStack(spacing: 2) {
            ForEach(0..<items.count, id: \.self) { index in
                Rectangle()
                    .fill(colorForIndex(index))
                    .frame(maxWidth: .infinity)
                    .frame(height: 8)
                    .frame(width: CGFloat(items[index].percentage * 2)) // Simplified visualization
            }
        }
        .cornerRadius(4)
    }
    
    private func colorForIndex(_ index: Int) -> Color {
        let colors = [Color.blue, Color.purple, Color.orange, Color.green, Color.teal]
        return colors[index % colors.count]
    }
}
