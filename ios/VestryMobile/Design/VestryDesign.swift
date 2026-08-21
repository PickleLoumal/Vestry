import SwiftUI
#if canImport(UIKit)
import UIKit
#elseif canImport(AppKit)
import AppKit
#endif

enum VestryDesign {
    static let cobalt = Color(red: 0.08, green: 0.32, blue: 0.96)
    static let ink = Color(red: 0.07, green: 0.07, blue: 0.08)
    static let secondaryInk = Color(red: 0.36, green: 0.36, blue: 0.39)
    static let success = Color(red: 0.08, green: 0.65, blue: 0.32)
    static let warning = Color(red: 0.92, green: 0.56, blue: 0.08)
    static let canvas = Color(red: 0.985, green: 0.98, blue: 0.97)
}

struct VestryCanvas: View {
    var body: some View {
        ZStack {
            VestryDesign.canvas
            Circle()
                .fill(Color.blue.opacity(0.09))
                .frame(width: 360, height: 360)
                .blur(radius: 74)
                .offset(x: 180, y: -310)
            Circle()
                .fill(Color.orange.opacity(0.07))
                .frame(width: 310, height: 310)
                .blur(radius: 80)
                .offset(x: -190, y: 330)
        }
        .ignoresSafeArea()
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
                .font(.subheadline.weight(.medium))
                .lineLimit(1)
                .padding(.horizontal, 13)
                .frame(minHeight: 44)
        }
        .buttonStyle(.plain)
        .glassEffect(
            .regular
                .tint(isSelected ? VestryDesign.cobalt.opacity(0.22) : nil)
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
        Label(state.title, systemImage: state.systemImage)
            .font(.caption2.weight(.semibold))
            .foregroundStyle(tint)
            .padding(.horizontal, 9)
            .padding(.vertical, 5)
            .glassEffect(.regular.tint(tint.opacity(0.12)), in: .capsule)
    }
}

struct SectionEyebrow: View {
    let text: String

    var body: some View {
        Text(text.uppercased())
            .font(.caption.weight(.semibold))
            .tracking(0.5)
            .foregroundStyle(.secondary)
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
            .font(.title2)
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
