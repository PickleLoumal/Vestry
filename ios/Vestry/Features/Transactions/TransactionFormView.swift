import SwiftUI

struct TransactionFormView: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(AppState.self) private var appState
    @State private var viewModel = TransactionFormViewModel()
    
    var body: some View {
        NavigationStack {
            Form {
                Section(header: Text("Transaction Type")) {
                    Picker("Type", selection: $viewModel.type) {
                        Text("Expense").tag("expense")
                        Text("Income").tag("income")
                        Text("Transfer").tag("transfer")
                    }
                    .pickerStyle(.segmented)
                }
                
                Section(header: Text("Details")) {
                    TextField("Amount", text: $viewModel.amount)
                        .keyboardType(.decimalPad)
                    
                    TextField("Description", text: $viewModel.description)
                    
                    DatePicker("Date", selection: $viewModel.date, displayedComponents: .date)
                }
                
                Section {
                    Button(action: {
                        Task {
                            if let id = appState.selectedLedgerId {
                                await viewModel.saveTransaction(ledgerId: id)
                                dismiss()
                            }
                        }
                    }) {
                        HStack {
                            Text("Create Transaction")
                            Spacer()
                            if viewModel.isSaving {
                                ProgressView()
                            }
                        }
                    }
                    .disabled(viewModel.isSaving || viewModel.amount.isEmpty)
                }
                
                if let error = viewModel.errorMessage {
                    Section {
                        Text(error)
                            .foregroundColor(VestryTheme.trendDown)
                            .font(.caption)
                    }
                }
            }
            .navigationTitle("New Transaction")
            .toolbar {
                ToolbarItem(placement: .navigationBarLeading) {
                    Button("Cancel") {
                        dismiss()
                    }
                }
            }
        }
    }
}
