import Foundation
import Observation

struct ChatMessage: Identifiable, Equatable {
    let id = UUID()
    var text: String
    let isUser: Bool
    var attributedAnswer: AttributedAnswer? = nil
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
        
        let assistantMessage = ChatMessage(text: "", isUser: false)
        messages.append(assistantMessage)
        
        do {
            let stream = try await AgentService.shared.streamAnalysis(query: query, ledgerId: ledgerId)
            
            for try await chunk in stream {
                switch chunk {
                case .phase(let phase):
                    await MainActor.run {
                        if let message = phase.message {
                            self.logs.append(message)
                        }
                    }
                case .workUpdate:
                    await MainActor.run {
                        self.logs.append("Working")
                    }
                case .assistantMessageDelta(let message):
                    await MainActor.run {
                        let lastIndex = self.messages.count - 1
                        self.messages[lastIndex].text += message.delta
                    }
                case .assistantMessage(let message):
                    await MainActor.run {
                        let lastIndex = self.messages.count - 1
                        self.messages[lastIndex].text = message.text
                    }
                case .answerDocument(let event):
                    await MainActor.run {
                        let lastIndex = self.messages.count - 1
                        self.messages[lastIndex].text = event.answer.document.plainText
                        self.messages[lastIndex].attributedAnswer = event.answer
                    }
                case .error(let error):
                    await MainActor.run {
                        self.errorMessage(error.message)
                    }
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
