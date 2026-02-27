import SwiftUI

struct RunwayCard: View {
    @State private var monthsRemaining: Int = 12
    @State private var status: String = "Stable"
    
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack {
                Text("Runway")
                    .font(.subheadline)
                    .foregroundColor(VestryTheme.secondaryForeground)
                Spacer()
                Text(status)
                    .font(.caption)
                    .foregroundColor(VestryTheme.trendUp)
                    .padding(.horizontal, 8)
                    .padding(.vertical, 4)
                    .background(VestryTheme.trendUp.opacity(0.1))
                    .cornerRadius(4)
            }
            
            HStack(alignment: .firstTextBaseline, spacing: 4) {
                Text("\(monthsRemaining)")
                    .font(.system(size: 34, weight: .bold, design: .monospaced))
                    .foregroundColor(VestryTheme.foreground)
                Text("Months")
                    .font(.headline)
                    .foregroundColor(VestryTheme.secondaryForeground)
            }
            
            Text("Estimated based on average spending")
                .font(.caption)
                .foregroundColor(VestryTheme.secondaryForeground)
        }
        .padding()
        .background(VestryTheme.zinc900)
        .cornerRadius(16)
        .overlay(
            RoundedRectangle(cornerRadius: 16)
                .stroke(VestryTheme.zinc800, lineWidth: 1)
        )
    }
}
