import SwiftUI

struct MoreView: View {
    var body: some View {
        NavigationStack {
            List {
                Section(header: Text("Management")) {
                    NavigationLink(destination: Text("Subscriptions Management")) {
                        Label("Subscriptions", systemImage: "calendar.badge.clock")
                    }
                    NavigationLink(destination: Text("Budgets")) {
                        Label("Budgets", systemImage: "chart.pie.fill")
                    }
                    NavigationLink(destination: Text("Piggy Banks")) {
                        Label("Piggy Banks", systemImage: "archivebox.fill")
                    }
                }
                
                Section(header: Text("Infrastructure")) {
                    NavigationLink(destination: Text("Accounts")) {
                        Label("Accounts", systemImage: "creditcard.fill")
                    }
                    NavigationLink(destination: Text("Categories")) {
                        Label("Categories", systemImage: "tag.fill")
                    }
                }
                
                Section(header: Text("Tools")) {
                    NavigationLink(destination: Text("Installments")) {
                        Label("Installments", systemImage: "divide.circle")
                    }
                    NavigationLink(destination: Text("Market Data")) {
                        Label("Market", systemImage: "chart.line.uptrend.xyaxis")
                    }
                }
            }
            .navigationTitle("More")
        }
    }
}
