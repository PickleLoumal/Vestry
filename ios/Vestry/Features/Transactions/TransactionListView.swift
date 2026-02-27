import SwiftUI

struct TransactionListView: View {
    @Environment(AppState.self) private var appState
    @State private var viewModel = TransactionListViewModel()
    @State private var isShowingCreateForm = false
    
    var body: some View {
        NavigationStack {
            List {
                if viewModel.isLoading && viewModel.transactions.isEmpty {
                    ProgressView()
                } else if viewModel.transactions.isEmpty {
                    ContentUnavailableView("No Transactions", systemImage: "tray")
                } else {
                    ForEach(viewModel.transactions) { transaction in
                        TransactionRow(transaction: transaction)
                            .onAppear {
                                if transaction.id == viewModel.transactions.last?.id {
                                    if let id = appState.selectedLedgerId {
                                        Task {
                                            await viewModel.fetchTransactions(ledgerId: id)
                                        }
                                    }
                                }
                            }
                    }
                }
                
                if viewModel.isLoading && !viewModel.transactions.isEmpty {
                    HStack {
                        Spacer()
                        ProgressView()
                        Spacer()
                    }
                    .padding()
                }
            }
            .navigationTitle("Transactions")
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button(action: { isShowingCreateForm = true }) {
                        Image(systemName: "plus")
                    }
                }
            }
            .refreshable {
                if let id = appState.selectedLedgerId {
                    await viewModel.fetchTransactions(ledgerId: id, refresh: true)
                }
            }
            .onAppear {
                if let id = appState.selectedLedgerId {
                    Task {
                        await viewModel.fetchTransactions(ledgerId: id)
                    }
                }
            }
            .sheet(isPresented: $isShowingCreateForm) {
                TransactionFormView()
            }
        }
    }
}
