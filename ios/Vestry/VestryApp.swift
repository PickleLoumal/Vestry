import SwiftUI

@main
struct VestryApp: App {
    @State private var appState = AppState()
    
    var body: some Scene {
        WindowGroup {
            AppTabView()
                .environment(appState)
                .preferredColorScheme(.dark)
        }
    }
}
