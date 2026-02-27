import SwiftUI

struct DashboardView: View {
    @Environment(AppState.self) private var appState
    @State private var viewModel = DashboardViewModel()
    
    var body: some View {
        NavigationStack {
            ScrollView {
                VStack(spacing: 16) {
                    if viewModel.isLoading {
                        ProgressView()
                    } else if let netWorth = viewModel.netWorth {
                        NetWorthCard(netWorth: netWorth)
                        
                        RunwayCard()
                        
                        Text("Financial Structure")
                            .font(.headline)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.horizontal)
                        
                        FinancialStructureList(structure: netWorth.financialStructure)
                    } else {
                        ContentUnavailableView("No Data Available", systemImage: "chart.pie")
                    }
                }
                .padding()
            }
            .navigationTitle("Dashboard")
            .refreshable {
                if let id = appState.selectedLedgerId {
                    await viewModel.fetchNetWorth(ledgerId: id)
                }
            }
            .onAppear {
                if let id = appState.selectedLedgerId {
                    Task {
                        await viewModel.fetchNetWorth(ledgerId: id)
                    }
                }
            }
        }
    }
}

struct FinancialStructureList: View {
    let structure: FinancialStructure
    
    var body: some View {
        VStack(spacing: 12) {
            HStack {
                Text("Liquidity Ratio")
                Spacer()
                Text(String(format: "%.2f", structure.liquidityRatio ?? 0.0))
                    .monospacedDigit()
            }
            Divider()
            HStack {
                Text("Debt-to-Asset Ratio")
                Spacer()
                Text(String(format: "%.1f%%", (structure.debtToAssetRatio ?? 0.0) * 100))
                    .monospacedDigit()
            }
        }
        .padding()
        .background(VestryTheme.zinc900)
        .cornerRadius(12)
    }
}
