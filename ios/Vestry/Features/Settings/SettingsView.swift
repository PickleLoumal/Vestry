import SwiftUI

struct SettingsView: View {
    @Environment(AppState.self) private var appState
    @State private var viewModel = SettingsViewModel()
    
    var body: some View {
        @Bindable var bindableAppState = appState
        
        NavigationStack {
            Form {
                Section(header: Text("Server Configuration")) {
                    TextField("Base URL", text: $viewModel.baseUrl)
                        .keyboardType(.URL)
                        .autocapitalization(.none)
                        .disableAutocorrection(true)
                    
                    SecureField("API Token", text: $viewModel.token)
                }
                
                Section {
                    Button(action: {
                        Task {
                            await viewModel.saveAndVerify(appState: appState)
                        }
                    }) {
                        HStack {
                            Text("Connect & Verify")
                            Spacer()
                            if viewModel.isChecking {
                                ProgressView()
                            }
                        }
                    }
                    .disabled(viewModel.isChecking || viewModel.baseUrl.isEmpty || viewModel.token.isEmpty)
                }
                
                if appState.isConfigured && !viewModel.ledgers.isEmpty {
                    Section(header: Text("Ledger Selection")) {
                        Picker("Select Ledger", selection: $bindableAppState.selectedLedgerId) {
                            Text("None").tag(String?.none)
                            ForEach(viewModel.ledgers) { ledger in
                                Text(ledger.name).tag(String?(ledger.id))
                            }
                        }
                    }
                }
                
                if let error = viewModel.errorMessage {
                    Section {
                        Text(error)
                            .foregroundColor(VestryTheme.trendDown)
                            .font(.caption)
                    }
                }
                
                if let success = viewModel.successMessage {
                    Section {
                        Text(success)
                            .foregroundColor(VestryTheme.trendUp)
                            .font(.caption)
                    }
                }
                
                if appState.isConfigured {
                    Section {
                        Button("Log Out", role: .destructive) {
                            viewModel.logout(appState: appState)
                        }
                    }
                }
            }
            .navigationTitle("Settings")
            .onAppear {
                if appState.isConfigured {
                    Task {
                        await viewModel.fetchLedgers()
                    }
                }
            }
        }
    }
}
