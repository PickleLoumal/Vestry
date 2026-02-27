import SwiftUI

struct AppTabView: View {
    @Environment(AppState.self) private var appState
    
    var body: some View {
        if appState.isConfigured {
            TabView {
                TransactionListView()
                    .tabItem {
                        Label("Transactions", systemImage: "list.bullet")
                    }
                
                DashboardView()
                    .tabItem {
                        Label("Dashboard", systemImage: "chart.bar")
                    }
                
                ChatView()
                    .tabItem {
                        Label("AI Chat", systemImage: "bubble.left")
                    }
                
                MoreView()
                    .tabItem {
                        Label("More", systemImage: "square.grid.2x2")
                    }
                
                SettingsView()
