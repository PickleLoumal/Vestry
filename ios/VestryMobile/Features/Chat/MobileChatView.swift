import SwiftData
import SwiftUI

struct MobileChatView: View {
    @Environment(\.modelContext) private var context
    @Environment(\.scenePhase) private var scenePhase
    @Environment(MobileCloudSession.self) private var cloud
    @Query(sort: \MobileConversation.updatedAt, order: .reverse) private var conversations: [MobileConversation]
    @Query(sort: \MobileChatMessage.createdAt) private var allMessages: [MobileChatMessage]
    @State private var controller = MobileChatController()
    @State private var selectedID: UUID?
    @State private var showingHistory = false
    @State private var draft = ""
    @FocusState private var focused: Bool

    private var owned: [MobileConversation] { conversations.filter { $0.ownerID == cloud.userID } }
    private var selected: MobileConversation? { owned.first { $0.id == selectedID } }
    private var messages: [MobileChatMessage] { allMessages.filter { $0.conversationID == selectedID } }

    var body: some View {
        NavigationStack {
            Group {
                if cloud.userID == nil {
                    CloudSignInView()
                } else {
                    conversationBody
                }
            }
            .background(VestryDesign.canvas)
            .navigationTitle("Vestry")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .topBarLeading) {
                    Button("对话记录", systemImage: "sidebar.left") { showingHistory = true }
                        .disabled(cloud.userID == nil)
                }
                ToolbarItemGroup(placement: .topBarTrailing) {
                    Button("新对话", systemImage: "square.and.pencil") {
                        persistDraft()
                        selectedID = nil
                        draft = ""
                        focused = true
                    }.disabled(cloud.userID == nil)
                    MobileSettingsButton()
                }
            }
            .sheet(isPresented: $showingHistory) { history }
            .task {
                if !controller.isSending { controller.restore(context: context) }
                if selectedID == nil { selectedID = owned.first?.id; draft = selected?.draft ?? "" }
            }
            .onChange(of: cloud.userID) { _, _ in
                controller.stop()
                selectedID = nil
                draft = ""
            }
            .onChange(of: draft) { _, value in selected?.draft = value }
            .onChange(of: scenePhase) { _, phase in if phase != .active { persistDraft() } }
            .onDisappear { persistDraft() }
        }
    }

    private var conversationBody: some View {
        ScrollViewReader { proxy in
            ScrollView {
                LazyVStack(alignment: .leading, spacing: 26) {
                    if messages.isEmpty {
                        VStack(alignment: .leading, spacing: 12) {
                            Image(systemName: "asterisk").font(.system(size: 32, weight: .ultraLight)).padding(.bottom, 12)
                            Text("有什么想聊的？").font(.system(size: 28, weight: .medium, design: .serif))
                        }.padding(.top, 80).padding(.bottom, 48).frame(maxWidth: .infinity, alignment: .leading)
                    }
                    ForEach(messages) { message in
                        messageView(message).id(message.id)
                    }
                    if let error = controller.error ?? cloud.error { InlineFailure(message: error) }
                    Color.clear.frame(height: 1).id("bottom")
                }.padding(20).frame(maxWidth: 720).frame(maxWidth: .infinity)
            }
            .defaultScrollAnchor(.bottom, for: .sizeChanges)
            .scrollDismissesKeyboard(.interactively)
            .safeAreaInset(edge: .bottom, spacing: 0) { composer }
            .onChange(of: messages.count) { _, _ in proxy.scrollTo("bottom", anchor: .bottom) }
        }
    }

    private func messageView(_ message: MobileChatMessage) -> some View {
        VStack(alignment: message.role == "user" ? .trailing : .leading, spacing: 12) {
            if message.role == "user" {
                Text(message.text).textSelection(.enabled).padding(.horizontal, 17).padding(.vertical, 12)
                    .background(VestryDesign.accent.opacity(0.07), in: .rect(cornerRadius: 22))
                    .frame(maxWidth: .infinity, alignment: .trailing)
            } else {
                if message.text.isEmpty && message.status == "streaming" {
                    ProgressView().controlSize(.small).frame(height: 24)
                } else {
                    Text(.init(message.text)).font(.body).lineSpacing(5).textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                if let failure = message.failure { InlineFailure(message: failure) }
                if message.status != "streaming" {
                    HStack(spacing: 18) {
                        ShareLink(item: message.text) { Image(systemName: "square.and.arrow.up") }
                            .disabled(message.text.isEmpty)
                        if message.status != "complete" {
                            Button("重试", systemImage: "arrow.clockwise") { retry(message) }.disabled(controller.isSending)
                        }
                        if message.status == "stopped" { Text("已停止").font(.caption) }
                    }.font(.footnote).foregroundStyle(.secondary)
                }
            }
        }
    }

    private var composer: some View {
        VStack(spacing: 8) {
            if !cloud.models.isEmpty {
                @Bindable var cloud = cloud
                HStack {
                    Picker("模型", selection: $cloud.selectedModelID) {
                        ForEach(cloud.models) { Text($0.name).tag($0.id) }
                    }.pickerStyle(.menu).font(.caption).tint(.secondary)
                    Spacer()
                }
            } else if cloud.error != nil {
                Button("重新连接") { Task { await cloud.refreshModels() } }.font(.footnote)
            }
            HStack(alignment: .bottom, spacing: 12) {
                TextField("问点什么…", text: $draft, axis: .vertical)
                    .lineLimit(1...6).focused($focused).padding(.vertical, 12)
                Button {
                    if controller.isSending { controller.stop() } else { send() }
                } label: {
                    Image(systemName: controller.isSending ? "stop.fill" : "arrow.up")
                        .font(.system(size: 16, weight: .semibold))
                        .foregroundStyle(Color(.systemBackground))
                        .frame(width: 36, height: 36)
                        .background(Color.primary, in: .circle)
                        .frame(width: 44, height: 44)
                }
                .disabled(!controller.isSending && (draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty || cloud.selectedModel == nil))
                .accessibilityLabel(controller.isSending ? "停止" : "发送")
            }.padding(.leading, 17).padding(.trailing, 5).padding(.vertical, 4)
                .background(VestryDesign.surface, in: .rect(cornerRadius: 28))
                .overlay { RoundedRectangle(cornerRadius: 28).strokeBorder(.primary.opacity(0.05), lineWidth: 1) }
        }.padding(.horizontal, 16).padding(.bottom, 10)
            .frame(maxWidth: 720).frame(maxWidth: .infinity)
            .background(VestryDesign.canvas)
    }

    private var history: some View {
        NavigationStack {
            List {
                ForEach(owned) { conversation in
                    Button {
                        persistDraft()
                        selectedID = conversation.id
                        draft = conversation.draft
                        showingHistory = false
                    } label: {
                        VStack(alignment: .leading, spacing: 5) {
                            Text(conversation.title).foregroundStyle(.primary).lineLimit(1)
                            Text(conversation.updatedAt, style: .date).font(.caption).foregroundStyle(.secondary)
                        }.padding(.vertical, 5)
                    }.deleteDisabled(controller.isSending)
                }.onDelete { offsets in
                    guard !controller.isSending else { return }
                    do {
                        for index in offsets {
                            let conversation = owned[index]
                            for message in allMessages where message.conversationID == conversation.id { context.delete(message) }
                            if selectedID == conversation.id { selectedID = nil; draft = "" }
                            context.delete(conversation)
                        }
                        try context.save()
                    } catch { context.rollback(); controller.error = error.localizedDescription }
                }
            }.navigationTitle("对话")
                .toolbar { ToolbarItem(placement: .confirmationAction) { Button("完成") { showingHistory = false } } }
        }
    }

    private func send() {
        guard let ownerID = cloud.userID else { return }
        let conversation = selected ?? MobileConversation(ownerID: ownerID)
        if selected == nil { context.insert(conversation); selectedID = conversation.id }
        conversation.draft = draft
        controller.send(conversation: conversation, cloud: cloud, context: context)
        draft = conversation.draft
        focused = false
    }

    private func retry(_ message: MobileChatMessage) {
        guard let index = messages.firstIndex(where: { $0.id == message.id }),
              let user = messages[..<index].last(where: { $0.role == "user" }) else { return }
        draft = user.text
        focused = true
    }

    private func persistDraft() {
        if selected == nil, !draft.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty, let ownerID = cloud.userID {
            let conversation = MobileConversation(ownerID: ownerID)
            conversation.draft = draft
            context.insert(conversation)
            selectedID = conversation.id
        } else { selected?.draft = draft }
        do { try context.save() } catch { controller.error = error.localizedDescription }
    }
}

struct CloudSignInView: View {
    @Environment(MobileCloudSession.self) private var cloud
    @State private var email = ""
    @State private var password = ""
    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 28) {
                Image(systemName: "asterisk").font(.system(size: 36, weight: .ultraLight))
                Text("登录 Vestry").font(.system(size: 28, weight: .medium, design: .serif))
                VStack(spacing: 0) {
                    TextField("邮箱", text: $email).textContentType(.username).keyboardType(.emailAddress)
                        .textInputAutocapitalization(.never).autocorrectionDisabled().padding(18)
                    Divider().padding(.leading, 18)
                    SecureField("密码", text: $password).textContentType(.password).padding(18)
                }.background(VestryDesign.surface, in: .rect(cornerRadius: 20))
                if let error = cloud.error { InlineFailure(message: error) }
                Button {
                    Task { await cloud.signIn(email: email, password: password); password = "" }
                } label: {
                    Group { if cloud.isBusy { ProgressView() } else { Text("登录") } }
                        .frame(maxWidth: .infinity, minHeight: 44)
                }.buttonStyle(.borderedProminent).buttonBorderShape(.capsule)
                    .disabled(cloud.isBusy || email.isEmpty || password.isEmpty)
            }.padding(28).padding(.top, 60).frame(maxWidth: 460).frame(maxWidth: .infinity)
        }
    }
}
