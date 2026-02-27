import SwiftUI

struct ChatView: View {
    @Environment(AppState.self) private var appState
    @State private var viewModel = ChatViewModel()
    @State private var messageText: String = ""
    @FocusState private var isFocused: Bool
    
    var body: some View {
        NavigationStack {
            VStack {
                ScrollViewReader { proxy in
                    ScrollView {
                        VStack(spacing: 16) {
                            ForEach(viewModel.messages) { message in
                                MessageBubble(message: message)
                                    .id(message.id)
                            }
                            
                            if viewModel.isThinking {
                                ThinkingIndicator(logs: viewModel.logs)
                            }
                        }
                        .padding()
                    }
                    .onChange(of: viewModel.messages.count) {
                        if let lastMessageId = viewModel.messages.last?.id {
                            proxy.scrollTo(lastMessageId, anchor: .bottom)
                        }
                    }
                }
                
                HStack(spacing: 12) {
                    TextField("Ask anything...", text: $messageText)
                        .padding(12)
                        .background(VestryTheme.zinc900)
                        .cornerRadius(20)
                        .overlay(
                            RoundedRectangle(cornerRadius: 20)
                                .stroke(VestryTheme.zinc800, lineWidth: 1)
                        )
                        .focused($isFocused)
                    
                    Button(action: {
                        let query = messageText
                        messageText = ""
                        isFocused = false
                        Task {
                            if let id = appState.selectedLedgerId {
                                await viewModel.sendMessage(query: query, ledgerId: id)
                            }
                        }
                    }) {
                        Image(systemName: "arrow.up.circle.fill")
                            .font(.system(size: 32))
                            .foregroundColor(VestryTheme.foreground)
                    }
                    .disabled(messageText.isEmpty || viewModel.isThinking)
                }
                .padding()
            }
            .navigationTitle("AI Chat")
            .background(VestryTheme.background)
        }
    }
}
