import SwiftUI

struct FinanceAmount: View {
    let amount: Decimal?
    let currency: String
    var prominent = false

    var body: some View {
        HStack(alignment: .firstTextBaseline, spacing: 6) {
            Text(amount.map { $0.formatted(.number.precision(.fractionLength(currency == "JPY" ? 0 : 2))) } ?? "—")
                .font(prominent ? .system(size: 38, weight: .medium, design: .rounded) : .body.weight(.medium))
                .tracking(prominent ? -1.2 : -0.3)
                .monospacedDigit()
                .contentTransition(.numericText())
            Text(currency).font(prominent ? .subheadline : .caption).foregroundStyle(.secondary)
        }
        .minimumScaleFactor(0.65)
        .lineLimit(1)
        .accessibilityElement(children: .combine)
    }
}

struct FinanceCard<Content: View>: View {
    @ViewBuilder var content: Content
    var body: some View {
        content
            .padding(20)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(VestryDesign.surface, in: .rect(cornerRadius: 24))
    }
}

struct MobileSettingsButton: View {
    @State private var isPresented = false
    var body: some View {
        Button("设置", systemImage: "person.crop.circle") { isPresented = true }
            .labelStyle(.iconOnly)
            .sheet(isPresented: $isPresented) { ProfileView() }
    }
}

struct InlineFailure: View {
    let message: String
    var body: some View {
        Label(message, systemImage: "exclamationmark.circle")
            .font(.footnote).foregroundStyle(.red)
            .frame(maxWidth: .infinity, alignment: .leading)
            .accessibilityLabel(message)
    }
}
