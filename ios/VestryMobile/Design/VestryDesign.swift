import Foundation
import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

enum VestryDesign {
    // Mirrors the canonical application tokens in frontend/src/index.css.
    static let accent = Color(red: 59 / 255, green: 74 / 255, blue: 99 / 255)
    static let primaryAction = accent
    static let ink = Color(red: 24 / 255, green: 24 / 255, blue: 27 / 255)
    static let secondaryInk = Color(red: 63 / 255, green: 63 / 255, blue: 70 / 255)
    static let mutedInk = Color(red: 113 / 255, green: 113 / 255, blue: 122 / 255)
    static let border = Color(red: 228 / 255, green: 228 / 255, blue: 231 / 255)
    static let surface = Color.white
    static let success = Color(red: 21 / 255, green: 128 / 255, blue: 61 / 255)
    static let warning = Color(red: 0.92, green: 0.56, blue: 0.08)
    static let canvas = Color(red: 250 / 255, green: 250 / 255, blue: 250 / 255)
}

struct VestryCanvas: View {
    var body: some View {
        VestryDesign.canvas
            .ignoresSafeArea()
    }
}

struct CurrencyFlagIcon: View {
    let code: String
    var size: CGFloat = 16

    private var normalizedCode: String {
        code.trimmingCharacters(in: .whitespacesAndNewlines).uppercased()
    }

    private var region: String? {
        let mappedRegions = [
            "ANG": "cw", "BOV": "bo", "CHE": "ch", "CHF": "ch", "CHW": "ch",
            "CLF": "cl", "CNH": "cn", "CNY": "cn", "COU": "co", "EUR": "eu",
            "GBP": "gb", "HKD": "hk", "JPY": "jp", "MXV": "mx", "SHP": "sh",
            "USD": "us", "UYI": "uy", "UYW": "uy", "VES": "ve", "XCD": "ag",
        ]
        if let mapped = mappedRegions[normalizedCode] { return mapped }
        guard normalizedCode.count == 3 else { return nil }
        return String(normalizedCode.prefix(2)).lowercased()
    }

    var body: some View {
        ZStack {
            Circle().fill(Color(.systemGray6))
            if let region,
               let url = URL(string: "https://flagcdn.com/w80/\(region).png")
            {
                AsyncImage(url: url) { phase in
                    if let image = phase.image {
                        image.resizable().scaledToFill()
                    } else {
                        fallback
                    }
                }
            } else {
                fallback
            }
        }
        .frame(width: size, height: size)
        .clipShape(.circle)
        .overlay {
            Circle().stroke(.black.opacity(0.06), lineWidth: 0.5)
        }
        .accessibilityHidden(true)
    }

    private var fallback: some View {
        Text(String(normalizedCode.prefix(2)))
            .font(.system(size: max(6, size * 0.38), weight: .semibold))
            .foregroundStyle(.secondary)
    }
}

struct GlassChip<Content: View>: View {
    let isSelected: Bool
    let action: () -> Void
    @ViewBuilder var content: Content

    init(
        isSelected: Bool = false,
        action: @escaping () -> Void,
        @ViewBuilder content: () -> Content
    ) {
        self.isSelected = isSelected
        self.action = action
        self.content = content()
    }

    var body: some View {
        Button(action: action) {
            content
                .font(.footnote.weight(.medium))
                .lineLimit(1)
                .padding(.horizontal, 13)
                .frame(minHeight: 44)
        }
        .buttonStyle(.plain)
        .glassEffect(
            .regular
                .tint(isSelected ? VestryDesign.accent.opacity(0.22) : nil)
                .interactive(),
            in: .capsule
        )
        .accessibilityAddTraits(isSelected ? .isSelected : [])
    }
}

struct SyncStatusPill: View {
    let state: TransactionSyncState

    private var tint: Color {
        switch state {
        case .posted: VestryDesign.success
        case .needsReview, .conflict: .red
        case .queued, .syncing: VestryDesign.warning
        case .local: .secondary
        }
    }

    var body: some View {
        Image(systemName: state.systemImage)
            .font(.footnote.weight(.semibold))
            .foregroundStyle(tint)
            .frame(width: 28, height: 28)
            .glassEffect(.regular.tint(tint.opacity(0.12)), in: .circle)
            .accessibilityLabel(state.title)
    }
}

struct MoneyParts: View {
    let minorUnits: Int64
    let currencyCode: String
    var sign = ""

    private var magnitude: Int64 {
        max(0, minorUnits)
    }

    private var integerText: String {
        let formatter = NumberFormatter()
        formatter.numberStyle = .decimal
        formatter.locale = Locale(identifier: "en_HK")
        formatter.minimumFractionDigits = 0
        formatter.maximumFractionDigits = 0
        formatter.usesGroupingSeparator = true
        return formatter.string(from: NSNumber(value: magnitude / 100)) ?? String(magnitude / 100)
    }

    private var fractionText: String {
        String(format: ".%02lld", magnitude % 100)
    }

    private var normalizedCurrency: String {
        switch currencyCode
            .trimmingCharacters(in: .whitespacesAndNewlines)
            .uppercased()
            .replacingOccurrences(of: " ", with: "")
        {
        case "HK$", "HKD$": "HKD"
        case "US$", "USD$", "$": "USD"
        case "CN¥", "CNY¥", "RMB", "RMB¥", "¥": "CNY"
        case let code: code
        }
    }

    private var accessibilityValue: String {
        "\(sign)\(integerText)\(fractionText) \(normalizedCurrency)"
    }

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 0) {
            Text("\(sign)\(integerText)")
                .font(.footnote)
            Text(fractionText)
                .font(.caption2)
                .foregroundStyle(.tertiary)
            Text(" \(normalizedCurrency)")
                .font(.caption2)
                .foregroundStyle(.tertiary)
        }
        .fontWeight(.regular)
        .monospacedDigit()
        .tracking(-0.2)
        .lineLimit(1)
        .fixedSize(horizontal: true, vertical: false)
        .accessibilityElement(children: .ignore)
        .accessibilityLabel(accessibilityValue)
    }
}

struct SectionEyebrow: View {
    let text: String

    var body: some View {
        Text(text.uppercased())
            .font(.caption2.weight(.semibold))
            .tracking(0.4)
            .foregroundStyle(.secondary)
    }
}

struct VestryPageHeader<Leading: View, Actions: View>: View {
    let title: String
    @ViewBuilder let leading: Leading
    @ViewBuilder let actions: Actions

    init(
        _ title: String,
        @ViewBuilder leading: () -> Leading,
        @ViewBuilder actions: () -> Actions
    ) {
        self.title = title
        self.leading = leading()
        self.actions = actions()
    }

    init(
        _ title: String,
        @ViewBuilder actions: () -> Actions
    ) where Leading == EmptyView {
        self.title = title
        self.leading = EmptyView()
        self.actions = actions()
    }

    var body: some View {
        HStack(spacing: 10) {
            leading
            Text(title)
                .font(.headline)
                .foregroundStyle(.primary)
                .lineLimit(1)
                .fixedSize(horizontal: true, vertical: false)
                .layoutPriority(1)
            Spacer(minLength: 12)
            actions
        }
        .padding(.horizontal, 20)
        .frame(minHeight: 52)
    }
}

struct ReceiptThumbnail: View {
    let data: Data
    var size: CGFloat = 68

    var body: some View {
        Group {
            #if canImport(UIKit)
            if let image = UIImage(data: data) {
                Image(uiImage: image).resizable().scaledToFill()
            } else {
                fallback
            }
            #elseif canImport(AppKit)
            if let image = NSImage(data: data) {
                Image(nsImage: image).resizable().scaledToFill()
            } else {
                fallback
            }
            #else
            fallback
            #endif
        }
        .frame(width: size, height: size)
        .clipShape(.rect(cornerRadius: 14))
    }

    private var fallback: some View {
        Image(systemName: "doc.text.image")
            .font(.body)
            .frame(maxWidth: .infinity, maxHeight: .infinity)
            .background(.quaternary)
    }
}

extension View {
    @ViewBuilder
    func vestryScrollEdgeEffect() -> some View {
        if #available(iOS 26.0, *) {
            self.scrollEdgeEffectStyle(.soft, for: .top)
        } else {
            self
        }
    }
}
