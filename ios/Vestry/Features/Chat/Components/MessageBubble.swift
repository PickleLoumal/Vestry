import SwiftUI

struct MessageBubble: View {
    let message: ChatMessage
    
    var body: some View {
        HStack {
            if message.isUser { Spacer() }
            
            VStack(alignment: message.isUser ? .trailing : .leading, spacing: 4) {
                if let answer = message.attributedAnswer {
                    // AnswerDocument.plainText is the canonical, validated iOS projection.
                    Text(answer.document.plainText)
                        .font(.body)
                        .padding(12)
                        .background(message.isUser ? VestryTheme.zinc200 : VestryTheme.zinc800)
                        .foregroundColor(message.isUser ? .black : VestryTheme.foreground)
                        .cornerRadius(16)
                } else {
                    Text(message.text)
                        .font(.body)
                        .padding(12)
                        .background(message.isUser ? VestryTheme.zinc200 : VestryTheme.zinc800)
                        .foregroundColor(message.isUser ? .black : VestryTheme.foreground)
                        .cornerRadius(16)
                }
            }
            
            if !message.isUser { Spacer() }
        }
    }
}
