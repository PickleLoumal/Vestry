import SwiftUI
import UIKit

@MainActor
final class IndependentPagePresenter: ObservableObject {
    private var pageController: UIHostingController<AnyView>?

    var isPresented: Bool { pageController != nil }

    func present(_ content: AnyView) {
        if let pageController {
            pageController.rootView = content
            return
        }

        guard let presenter = applicationPresenter() else { return }

        let pageController = UIHostingController(rootView: content)
        pageController.modalPresentationStyle = .overFullScreen
        pageController.modalTransitionStyle = .crossDissolve
        pageController.view.backgroundColor = .systemBackground
        self.pageController = pageController
        presenter.present(pageController, animated: true)
    }

    func dismiss() {
        guard let pageController else { return }
        self.pageController = nil
        pageController.dismiss(animated: true)
    }

    private func applicationPresenter() -> UIViewController? {
        guard let windowScene = UIApplication.shared.connectedScenes
            .compactMap({ $0 as? UIWindowScene })
            .first(where: {
                $0.activationState == .foregroundActive
                    && $0.session.role == .windowApplication
            }),
            let rootViewController = (
                windowScene.windows.first(where: \.isKeyWindow)
                    ?? windowScene.windows.first(where: {
                        !$0.isHidden && $0.alpha > 0 && $0.windowLevel == .normal
                    })
            )?.rootViewController
        else { return nil }

        return topViewController(from: rootViewController)
    }

    private func topViewController(from controller: UIViewController) -> UIViewController {
        if let presented = controller.presentedViewController,
           !presented.isBeingDismissed
        {
            return topViewController(from: presented)
        }
        if let navigation = controller as? UINavigationController,
           let visible = navigation.visibleViewController
        {
            return topViewController(from: visible)
        }
        if let tab = controller as? UITabBarController,
           let selected = tab.selectedViewController
        {
            return topViewController(from: selected)
        }
        return controller
    }
}

struct IndependentPickerPage<Content: View>: View {
    let onDismiss: () -> Void
    @ViewBuilder let content: Content

    init(
        onDismiss: @escaping () -> Void,
        @ViewBuilder content: () -> Content
    ) {
        self.onDismiss = onDismiss
        self.content = content()
    }

    var body: some View {
        ZStack {
            VestryCanvas()

            Color.black.opacity(0.56)
                .ignoresSafeArea()
                .onTapGesture(perform: onDismiss)

            content
        }
        .ignoresSafeArea()
    }
}

struct IndependentPickerPanel<Content: View>: View {
    let title: String
    let onDismiss: () -> Void
    @ViewBuilder let content: Content

    init(
        title: String,
        onDismiss: @escaping () -> Void,
        @ViewBuilder content: () -> Content
    ) {
        self.title = title
        self.onDismiss = onDismiss
        self.content = content()
    }

    var body: some View {
        VStack(spacing: 14) {
            HStack {
                Text(title)
                    .font(.subheadline.weight(.semibold))
                Spacer()
                Button(action: onDismiss) {
                    Image(systemName: "xmark")
                        .font(.body.weight(.medium))
                        .frame(width: 42, height: 42)
                }
                .buttonStyle(.plain)
                .background(.primary.opacity(0.06), in: .circle)
                .accessibilityLabel("关闭")
            }

            content
        }
        .padding(18)
        .frame(width: 344)
        .background(.regularMaterial, in: .rect(cornerRadius: 30))
        .shadow(color: .black.opacity(0.12), radius: 20, y: 8)
    }
}
