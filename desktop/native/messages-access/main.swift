import AppKit
import SwiftUI

// Independently reconstructed from SystemSettingsAccessoryWindow and its SwiftUI
// body in SkyComputerUseService: 0x100fbbe44, 0x100fc1c7c, 0x100fc1f5c.
final class AccessPanel: NSPanel {
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }
}

// Native NSHostingViewSuppressingSafeArea: 0x100fbe6a0–0x100fbeb40.
final class AccessoryHostingView<Content: View>: NSHostingView<Content> {
    private let fullArea = NSLayoutGuide()
    override var safeAreaInsets: NSEdgeInsets { NSEdgeInsets() }
    override var safeAreaRect: NSRect { frame }
    override var safeAreaLayoutGuide: NSLayoutGuide { fullArea }

    required init(rootView: Content) {
        super.init(rootView: rootView)
        addLayoutGuide(fullArea)
        NSLayoutConstraint.activate([
            fullArea.leadingAnchor.constraint(equalTo: leadingAnchor),
            fullArea.trailingAnchor.constraint(equalTo: trailingAnchor),
            fullArea.topAnchor.constraint(equalTo: topAnchor),
            fullArea.bottomAnchor.constraint(equalTo: bottomAnchor),
        ])
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) is unavailable") }
}

final class AccessoryViewController: NSViewController {
    let hostingView: AccessoryHostingView<AccessoryContent>
    init(content: AccessoryContent) {
        hostingView = AccessoryHostingView(rootView: content)
        super.init(nibName: nil, bundle: nil)
    }
    required init?(coder: NSCoder) { fatalError("init(coder:) is unavailable") }
    override func loadView() {
        view = NSView()
        hostingView.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(hostingView)
        NSLayoutConstraint.activate([
            hostingView.leadingAnchor.constraint(equalTo: view.leadingAnchor),
            hostingView.trailingAnchor.constraint(equalTo: view.trailingAnchor),
            hostingView.topAnchor.constraint(equalTo: view.topAnchor),
            hostingView.bottomAnchor.constraint(equalTo: view.bottomAnchor),
        ])
    }
}

private let hintArrow = NSImage(contentsOf: URL(fileURLWithPath: CommandLine.arguments[0])
    .deletingLastPathComponent().appendingPathComponent("HintArrow.png"))!

struct HintArrow: View {
    var body: some View {
        Image(nsImage: hintArrow)
            .resizable()
            .aspectRatio(contentMode: .fit)
            .frame(width: 28)
    }
}

struct Instructions: View {
    let name: String
    var body: some View {
        HStack(spacing: 8) {
            HintArrow()
                .padding(.top, 7)
                .shadow(color: .black.opacity(0.23), radius: 4, x: 0, y: 3)
                .opacity(0)
            (Text("Drag ").foregroundColor(.secondary)
             + Text(name).foregroundColor(.primary)
             + Text(" to the list to allow ").foregroundColor(.secondary)
             + Text("Full Disk Access").foregroundColor(.primary))
                .font(.body)
        }
    }
}

final class ApplicationDragView: NSView, NSDraggingSource {
    let applicationURL: URL
    let icon: NSImage
    let box = NSBox()
    let onDrag: (Bool) -> Void

    init(url: URL, name: String, onDrag: @escaping (Bool) -> Void) {
        self.applicationURL = url
        self.icon = NSWorkspace.shared.icon(forFile: url.path)
        self.onDrag = onDrag
        super.init(frame: .zero)
        icon.size = NSSize(width: 32, height: 32)
        box.boxType = .custom
        box.titlePosition = .noTitle
        box.cornerRadius = 7
        box.contentViewMargins = NSSize(width: 4, height: 5)
        box.translatesAutoresizingMaskIntoConstraints = false
        addSubview(box)
        let row = NSHostingView(rootView: HStack {
            Image(nsImage: icon).resizable().frame(width: 32, height: 32)
            Text(name).font(.body).foregroundColor(.primary)
            Spacer(minLength: 0)
        })
        box.contentView = row
        let instructions = NSHostingView(rootView: Instructions(name: name))
        instructions.translatesAutoresizingMaskIntoConstraints = false
        addSubview(instructions)
        NSLayoutConstraint.activate([
            box.leadingAnchor.constraint(equalTo: leadingAnchor),
            box.trailingAnchor.constraint(equalTo: trailingAnchor, constant: -10),
            box.bottomAnchor.constraint(equalTo: bottomAnchor, constant: -20),
            box.heightAnchor.constraint(equalToConstant: 42),
            instructions.leadingAnchor.constraint(equalTo: leadingAnchor),
            instructions.bottomAnchor.constraint(equalTo: box.topAnchor, constant: 7),
        ])
        updateColors()
    }

    required init?(coder: NSCoder) { fatalError("init(coder:) is unavailable") }

    private func updateColors() {
        let dark = effectiveAppearance.bestMatch(from: [.darkAqua, .aqua]) == .darkAqua
        box.fillColor = dark ? NSColor.black.withAlphaComponent(0.06) : NSColor.white.withAlphaComponent(0.65)
        box.borderColor = dark ? NSColor.white.withAlphaComponent(0.08)
            : NSColor(srgbRed: 223 / 255, green: 221 / 255, blue: 227 / 255, alpha: 1)
    }
    override func viewDidChangeEffectiveAppearance() {
        super.viewDidChangeEffectiveAppearance()
        updateColors()
    }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func hitTest(_ point: NSPoint) -> NSView? {
        // Only the application row is draggable; the instructions are not a handle.
        let local = convert(point, from: superview)
        return box.frame.contains(local) ? self : nil
    }
    override func mouseDown(with event: NSEvent) {
        onDrag(true)
        let item = NSDraggingItem(pasteboardWriter: applicationURL as NSURL)
        item.setDraggingFrame(NSRect(x: box.frame.minX + 4, y: box.frame.minY + 5, width: 32, height: 32), contents: icon)
        beginDraggingSession(with: [item], event: event, source: self)
    }
    func draggingSession(_ session: NSDraggingSession, sourceOperationMaskFor context: NSDraggingContext) -> NSDragOperation { .copy }
    func draggingSession(_ session: NSDraggingSession, endedAt screenPoint: NSPoint, operation: NSDragOperation) { onDrag(false) }
}

struct ApplicationRow: NSViewRepresentable {
    let url: URL
    let name: String
    let onDrag: (Bool) -> Void
    func makeNSView(context: Context) -> ApplicationDragView {
        ApplicationDragView(url: url, name: name, onDrag: onDrag)
    }
    func updateNSView(_ view: ApplicationDragView, context: Context) {}
}

struct AccessoryContent: View {
    let url: URL
    let name: String
    let onBack: () -> Void
    let onDrag: (Bool) -> Void
    private var backFill: NSColor {
        if #available(macOS 14.0, *) { return .tertiarySystemFill }
        return .quaternaryLabelColor
    }
    var body: some View {
        HStack(alignment: .bottom, spacing: 16) {
            Button(action: onBack) {
                Image(systemName: "chevron.left")
                    .font(.system(size: 13, weight: .semibold))
                    .foregroundColor(.primary)
                    .frame(width: 28, height: 28)
                    .background(Circle().fill(Color(nsColor: backFill)))
            }
            .buttonStyle(.plain)
            .accessibilityLabel("Back")
            .padding(.bottom, 27)
            ApplicationRow(url: url, name: name, onDrag: onDrag)
        }
        .padding(.leading, 18)
        .frame(width: 531, height: 110)
        .background(.regularMaterial)
    }
}

final class HintVisibility: ObservableObject {
    @Published var visible = false
}

final class HintWindow: NSPanel, NSWindowDelegate {
    let visibility = HintVisibility()
    override var canBecomeKey: Bool { false }
    override var canBecomeMain: Bool { false }

    func windowDidChangeOcclusionState(_ notification: Notification) {
        visibility.visible = occlusionState.contains(.visible)
    }
}

// Name the property-wrapper type explicitly; the SDK also exports a State macro.
private typealias HintState<Value> = SwiftUI.State<Value>

struct HintContent: View {
    @ObservedObject var visibility: HintVisibility
    @HintState private var stretched = false
    @HintState private var hovering = false
    private let spring = Animation.interpolatingSpring(mass: 1, stiffness: 200, damping: 11, initialVelocity: 0)

    var body: some View {
        // Native ArrowWindow.View: 0x100fbd67c–0x100fbd964.
        ZStack(alignment: .bottom) {
            HintArrow()
                .frame(maxHeight: .infinity, alignment: .bottom)
                .scaleEffect(x: stretched ? 1.15 : 1, y: stretched ? 1.6 : 1, anchor: .bottom)
                .shadow(color: .black.opacity(0.23), radius: 7, x: 0, y: 4)
                .offset(y: -10)
                .onHover { entered in
                    hovering = entered
                    if entered {
                        withAnimation(spring) { stretched = true }
                        DispatchQueue.main.asyncAfter(deadline: .now() + 0.25) {
                            withAnimation(spring) { stretched = false }
                        }
                    }
                }
        }
        .frame(width: 100, height: 100)
        // Native visibility task: 0x100fbdebc–0x100fbe4f0.
        .task(id: visibility.visible) {
            guard visibility.visible else {
                stretched = false
                return
            }
            do {
                try await Task.sleep(nanoseconds: 500_000_000)
                while !Task.isCancelled {
                    if !hovering { withAnimation(spring) { stretched = true } }
                    try await Task.sleep(nanoseconds: 250_000_000)
                    if !hovering { withAnimation(spring) { stretched = false } }
                    try await Task.sleep(nanoseconds: 4_000_000_000)
                }
            } catch {
                // Task.sleep is cancelled when the window becomes hidden.
                return
            }
        }
    }
}

final class AccessGuide {
    let panel = AccessPanel(contentRect: .zero, styleMask: NSWindow.StyleMask(rawValue: 0x8091), backing: .buffered, defer: false)
    let arrow = HintWindow(contentRect: NSRect(x: 0, y: 0, width: 100, height: 100), styleMask: [.borderless, .nonactivatingPanel], backing: .buffered, defer: false)
    var contentController: AccessoryViewController!
    var timer: Timer?
    var seenSettings = false
    var dragging = false
    var hadAccess = false

    func emit(_ message: String) { FileHandle.standardOutput.write(Data((message + "\n").utf8)) }
    func finish(_ outcome: String) {
        timer?.invalidate()
        emit(outcome)
        NSApp.terminate(nil)
    }
    func fullDiskAccess() -> Bool {
        FileManager.default.isReadableFile(atPath: "/Library/Preferences/com.apple.TimeMachine.plist")
    }
    func start(url: URL, name: String) {
        hadAccess = fullDiskAccess()
        panel.isReleasedWhenClosed = false
        panel.level = .floating
        panel.isMovable = false
        panel.titleVisibility = .hidden
        panel.titlebarAppearsTransparent = true
        panel.toolbarStyle = .unified
        panel.collectionBehavior = NSWindow.CollectionBehavior(rawValue: 0x24a)
        panel.isOpaque = false
        panel.backgroundColor = NSColor.white.withAlphaComponent(0.001)
        contentController = AccessoryViewController(content: AccessoryContent(url: url, name: name, onBack: { self.finish("cancelled") }, onDrag: { active in
            self.dragging = active
            if active { self.arrow.orderOut(nil) }
        }))
        panel.contentViewController = contentController
        arrow.isReleasedWhenClosed = false
        arrow.isOpaque = false
        arrow.backgroundColor = .clear
        arrow.hasShadow = false
        arrow.level = .floating
        arrow.collectionBehavior = .managed
        arrow.delegate = arrow
        arrow.contentView = NSHostingView(rootView: HintContent(visibility: arrow.visibility))
        panel.addChildWindow(arrow, ordered: .above)
        guard NSWorkspace.shared.open(URL(string: "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles")!) else {
            finish("failed")
            return
        }
        timer = Timer(timeInterval: 0.2, repeats: true) { [self] _ in update() }
        RunLoop.main.add(timer!, forMode: .common)
        emit("ready")
    }
    func settingsFrame(pid: pid_t) -> NSRect? {
        guard let windows = CGWindowListCopyWindowInfo(.optionOnScreenOnly, kCGNullWindowID) as? [[String: Any]],
              let screen = NSScreen.screens.first else { return nil }
        for window in windows where window[kCGWindowOwnerPID as String] as? Int32 == pid && window[kCGWindowLayer as String] as? Int == 0 {
            if let bounds = window[kCGWindowBounds as String] as? NSDictionary,
               let frame = CGRect(dictionaryRepresentation: bounds), frame.width > 300 {
                return NSRect(x: frame.minX, y: screen.frame.height - frame.maxY, width: frame.width, height: frame.height)
            }
        }
        return nil
    }
    func update() {
        let settings = NSRunningApplication.runningApplications(withBundleIdentifier: "com.apple.systempreferences").first
        if let settings, let frame = settingsFrame(pid: settings.processIdentifier) {
            seenSettings = true
            let size = contentController.hostingView.fittingSize
            let contentRect = NSRect(x: frame.maxX - size.width - 10, y: frame.minY + 10,
                                     width: size.width, height: size.height).integral
            panel.setFrame(panel.frameRect(forContentRect: contentRect).integral, display: false)
            let origin = panel.frame.origin
            arrow.setFrame(NSRect(x: origin.x + 31, y: origin.y + 60, width: 100, height: 100), display: false)
            let front = NSWorkspace.shared.frontmostApplication?.processIdentifier
            if front == settings.processIdentifier || front == ProcessInfo.processInfo.processIdentifier || dragging {
                panel.orderFrontRegardless()
                if !dragging { arrow.orderFrontRegardless() }
            } else {
                arrow.orderOut(nil)
                panel.orderOut(nil)
            }
        } else if seenSettings {
            finish("cancelled")
            return
        }
        let allowed = fullDiskAccess()
        if !hadAccess && allowed { finish("granted") }
        hadAccess = allowed
    }
}

let application = NSApplication.shared
application.setActivationPolicy(.accessory)
application.finishLaunching()
let guide = AccessGuide()
guide.start(url: URL(fileURLWithPath: CommandLine.arguments[1]), name: CommandLine.arguments[2])
application.run()
