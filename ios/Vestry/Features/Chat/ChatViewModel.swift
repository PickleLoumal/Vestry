import Foundation
import Observation

struct ChatMessage: Identifiable, Equatable {
    let id = UUID()
    let text: String
    let isUser: Bool
    var markdown: String? = nil
}

@Observable
final class ChatViewModel {
    var messages: [ChatMessage] = []
    var isThinking: Bool = false
    var logs: [String] = []
    
    func sendMessage(query: String, ledgerId: String) async {
        let userMessage = ChatMessage(text: query, isUser: true)
        messages.append(userMessage)
        
        isThinking = true
        logs = []
        
        var assistantMessage = ChatMessage(text: "", isUser: false)
        messages.append(assistantMessage)
        
        do {
            let stream = try await AgentService.shared.streamAnalysis(query: query, ledgerId: ledgerId)
            
            for try await chunk in stream {
                switch chunk {
                case .log(let log):
                    await MainActor.run {
                        self.logs.append(log.message)
                    }
                case .textStream(let text):
                    await MainActor.run {
                        let lastIndex = self.messages.count - 1
                        self.messages[lastIndex] = ChatMessage(
                            text: self.messages[lastIndex].text + text.text,
                            isUser: false
                        )
                    }
                case .result(let result):
                    await MainActor.run {
                        let lastIndex = self.messages.count - 1
                        self.messages[lastIndex] = ChatMessage(
                            text: self.messages[lastIndex].text,
                            isUser: false,
                            markdown: result.markdown
                        )
                    }
                case .error(let error):
                    await MainActor.run {
                        self.errorMessage(error.error)
                    }
                default:
                    break
                }
            }
            
            await MainActor.run {
                self.isThinking = false
            }
        } catch {
            await MainActor.run {
                self.errorMessage(error.localizedDescription)
                self.isThinking = false
            }
        }
    }
    
    private func errorMessage(_ error: String) {
        messages.append(ChatMessage(text: "Error: \(error)", isUser: false))
    }
}
