import SwiftUI

struct VestryTheme {
    // Zinc Palette
    static let zinc50 = Color(hex: "#fafafa")
    static let zinc100 = Color(hex: "#f4f4f5")
    static let zinc200 = Color(hex: "#e4e4e7")
    static let zinc300 = Color(hex: "#d4d4d8")
    static let zinc400 = Color(hex: "#a1a1aa")
    static let zinc500 = Color(hex: "#71717a")
    static let zinc600 = Color(hex: "#52525b")
    static let zinc700 = Color(hex: "#3f3f46")
    static let zinc800 = Color(hex: "#27272a")
    static let zinc900 = Color(hex: "#18181b")
    static let zinc950 = Color(hex: "#09090b")
    
    // Semantic Colors
    static let background = zinc950
    static let foreground = zinc50
    static let secondaryForeground = zinc400
    
    // Trend Colors
    static let trendUp = Color(hex: "#22c55e")   // Green
    static let trendDown = Color(hex: "#ef4444") // Red
}

extension Color {
    init(hex: String) {
        let hex = hex.trimmingCharacters(in: CharacterSet.alphanumerics.inverted)
        var int: UInt64 = 0
        Scanner(string: hex).scanHexInt64(&int)
        let a, r, g, b: UInt64
        switch hex.count {
        case 3: // RGB (12-bit)
            (a, r, g, b) = (255, (int >> 8) * 17, (int >> 4 & 0xF) * 17, (int & 0xF) * 17)
        case 6: // RGB (24-bit)
            (a, r, g, b) = (255, int >> 16, int >> 8 & 0xFF, int & 0xFF)
        case 8: // ARGB (32-bit)
            (a, r, g, b) = (int >> 24, int >> 16 & 0xFF, int >> 8 & 0xFF, int & 0xFF)
        default:
            (a, r, g, b) = (1, 1, 1, 0)
        }
        self.init(
            .sRGB,
            red: Double(r) / 255,
            green: Double(g) / 255,
            blue: Double(b) / 255,
            opacity: Double(a) / 255
        )
    }
}
