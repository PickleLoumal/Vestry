import SwiftUI

struct ThinkingIndicator: View {
    let logs: [String]
    
    var body: some View {
        HStack {
            VStack(alignment: .leading, spacing: 8) {
                HStack(spacing: 8) {
                    ProgressView()
                        .scaleEffect(0.8)
                    Text("AI is thinking...")
                        .font(.caption)
                        .foregroundColor(VestryTheme.secondaryForeground)
                }
                
                if let lastLog = logs.last {
                    Text(lastLog)
                        .font(.caption2)
                        .foregroundColor(VestryTheme.zinc500)
                        .italic()
                        .transition(.opacity)
                }
            }
            .padding(12)
            .background(VestryTheme.zinc900.opacity(0.5))
            .cornerRadius(12)
            
            Spacer()
        }
    }
}
