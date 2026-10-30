import AppKit

// A presentation-only process. Commands arrive over stdin; actions leave over stdout.
// Closing the parent's pipe terminates the helper, including after installation.
final class UpdateWindow: NSObject, NSApplicationDelegate, NSWindowDelegate {
    private let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 620, height: 470),
                                  styleMask: [.titled, .closable, .miniaturizable],
                                  backing: .buffered, defer: false)
    private var phase = ""
    private var version = ""
    private var root = NSStackView()
    private var heading = NSTextField(labelWithString: "")
    private var detail = NSTextField(wrappingLabelWithString: "")
    private var progress = NSProgressIndicator()
    private var downloadPreference: NSButton?
    private var controls: [NSButton] = []
    private var hostIcon: NSImage?

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.delegate = self
        window.isReleasedWhenClosed = false
        window.title = "Vestry Software Update"
        window.center()
        if CommandLine.arguments.count > 1 {
            hostIcon = NSWorkspace.shared.icon(forFile: CommandLine.arguments[1])
            NSApp.applicationIconImage = hostIcon
        }
        DispatchQueue.global(qos: .userInitiated).async {
            while let line = readLine() {
                guard let data = line.data(using: .utf8),
                      let message = try? JSONSerialization.jsonObject(with: data) as? [String: Any] else { continue }
                DispatchQueue.main.async { self.receive(message) }
            }
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
    }

    private func emit(_ action: String, value: Bool? = nil) {
        var message: [String: Any] = ["action": action]
        if let value { message["value"] = value }
        guard let data = try? JSONSerialization.data(withJSONObject: message) else { return }
        FileHandle.standardOutput.write(data + Data([10]))
    }

    func windowShouldClose(_ sender: NSWindow) -> Bool {
        if ["draining", "handing-off"].contains(phase) { return false }
        emit(phase == "checking" ? "cancel" : "later")
        window.orderOut(nil)
        return false
    }

    @objc private func pressed(_ sender: NSButton) {
        guard let action = sender.identifier?.rawValue else { return }
        if action == "autoDownload" { emit(action, value: sender.state == .on); return }
        // The authoritative state will re-enable controls after the action settles.
        controls.forEach { $0.isEnabled = false }
        emit(action)
    }

    private func button(_ title: String, _ action: String, primary: Bool = false) -> NSButton {
        let button = NSButton(title: title, target: self, action: #selector(pressed(_:)))
        button.bezelStyle = .rounded
        button.controlSize = .large
        button.identifier = NSUserInterfaceItemIdentifier(action)
        if primary { button.keyEquivalent = "\r" }
        controls.append(button)
        return button
    }

    private func notes(_ text: String) -> NSScrollView {
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.borderType = .bezelBorder
        let view = NSTextView(frame: NSRect(x: 0, y: 0, width: 592, height: 270))
        view.isEditable = false
        view.isSelectable = true
        view.textContainerInset = NSSize(width: 14, height: 12)
        view.isHorizontallyResizable = false
        view.isVerticallyResizable = true
        view.minSize = NSSize(width: 0, height: 270)
        view.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
        view.autoresizingMask = [.width]
        view.textContainer?.widthTracksTextView = true
        let result = NSMutableAttributedString()
        // Foundation handles inline Markdown; AppKit supplies paragraph typography.
        for line in text.components(separatedBy: "\n") {
            let headingLevel = line.prefix(while: { $0 == "#" }).count
            let isHeading = (1...6).contains(headingLevel) && line.dropFirst(headingLevel).hasPrefix(" ")
            let content = isHeading ? String(line.dropFirst(headingLevel + 1)) : line
            let parsed = try? AttributedString(markdown: content,
                options: .init(interpretedSyntax: .inlineOnlyPreservingWhitespace))
            let paragraph = NSMutableAttributedString(attributedString: parsed.map { NSAttributedString($0) }
                ?? NSAttributedString(string: content))
            let range = NSRange(location: 0, length: paragraph.length)
            paragraph.addAttributes([
                .font: isHeading ? NSFont.boldSystemFont(ofSize: headingLevel <= 2 ? 17 : 14) : NSFont.systemFont(ofSize: 13),
                .foregroundColor: NSColor.labelColor,
            ], range: range)
            result.append(paragraph)
            result.append(NSAttributedString(string: "\n"))
        }
        view.textStorage?.setAttributedString(result)
        scroll.documentView = view
        scroll.heightAnchor.constraint(equalToConstant: 270).isActive = true
        return scroll
    }

    private func rebuild(_ message: [String: Any]) {
        controls = []
        downloadPreference = nil
        let available = phase == "available"
        let size = NSSize(width: available ? 640 : 480, height: available ? 490 : 190)
        let top = window.frame.maxY
        window.setContentSize(size)
        window.setFrameOrigin(NSPoint(x: window.frame.minX, y: top - window.frame.height))
        let content = NSView()
        window.contentView = content
        root = NSStackView()
        root.orientation = .vertical
        root.alignment = .leading
        root.spacing = 16
        root.translatesAutoresizingMaskIntoConstraints = false
        content.addSubview(root)
        NSLayoutConstraint.activate([
            root.leadingAnchor.constraint(equalTo: content.leadingAnchor, constant: 24),
            root.trailingAnchor.constraint(equalTo: content.trailingAnchor, constant: -24),
            root.topAnchor.constraint(equalTo: content.topAnchor, constant: 22),
            root.bottomAnchor.constraint(lessThanOrEqualTo: content.bottomAnchor, constant: -20),
        ])
        let icon = NSImageView()
        icon.image = hostIcon
        icon.widthAnchor.constraint(equalToConstant: 56).isActive = true
        icon.heightAnchor.constraint(equalToConstant: 56).isActive = true
        heading = NSTextField(wrappingLabelWithString: "")
        heading.font = .boldSystemFont(ofSize: 16)
        detail = NSTextField(wrappingLabelWithString: "")
        detail.font = .systemFont(ofSize: 13)
        detail.textColor = .secondaryLabelColor
        let labels = NSStackView(views: [heading, detail])
        labels.orientation = .vertical
        labels.alignment = .leading
        labels.spacing = 7
        let header = NSStackView(views: [icon, labels])
        header.spacing = 16
        header.alignment = .top
        root.addArrangedSubview(header)
        header.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
        if available {
            let releaseNotes = message["releaseNotes"] as? String ?? ""
            let scroll = notes(releaseNotes.isEmpty ? "Release notes are not available for this version." : releaseNotes)
            root.addArrangedSubview(scroll)
            scroll.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
            let checkbox = NSButton(checkboxWithTitle: "Automatically download updates in the future",
                                    target: self, action: #selector(pressed(_:)))
            checkbox.identifier = NSUserInterfaceItemIdentifier("autoDownload")
            downloadPreference = checkbox
            root.addArrangedSubview(checkbox)
        } else if ["checking", "downloading", "staging", "ready", "draining", "handing-off"].contains(phase) {
            progress = NSProgressIndicator()
            progress.style = .bar
            progress.minValue = 0
            progress.maxValue = 100
            root.addArrangedSubview(progress)
            progress.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
        }
        var buttons: [NSView] = []
        if available { buttons.append(button("Skip This Version", "skip")) }
        let spacer = NSView()
        spacer.setContentHuggingPriority(.defaultLow, for: .horizontal)
        buttons.append(spacer)
        switch phase {
        case "available": buttons += [button("Remind Me Later", "later"), button("Download Update", "download", primary: true)]
        case "checking", "downloading": buttons.append(button("Cancel", "cancel"))
        case "ready": buttons += [button("Later", "later"), button("Install and Relaunch", "install", primary: true)]
        case "staging": buttons.append(button("Close", "later"))
        case "failed": buttons += [button("Close", "later"), button("Try Again", "check", primary: true)]
        case "idle": buttons.append(button("OK", "later", primary: true))
        default: break
        }
        let row = NSStackView(views: buttons)
        row.spacing = 8
        root.addArrangedSubview(row)
        row.widthAnchor.constraint(equalTo: root.widthAnchor).isActive = true
    }

    private func receive(_ message: [String: Any]) {
        if message["command"] as? String == "hide" { window.orderOut(nil); return }
        guard message["command"] as? String == "render",
              let state = message["state"] as? [String: Any], let nextPhase = state["phase"] as? String else { return }
        let nextVersion = state["version"] as? String ?? ""
        if phase != nextPhase || version != nextVersion {
            phase = nextPhase
            version = nextVersion
            rebuild(message)
        }
        let current = message["currentVersion"] as? String ?? ""
        switch phase {
        case "checking": heading.stringValue = "Checking for updates…"; detail.stringValue = "Vestry \(current)"
        case "available": heading.stringValue = "A new version of Vestry is available!"; detail.stringValue = "Vestry \(version) is available. You currently have \(current)."
        case "downloading":
            heading.stringValue = "Downloading update…"
            let transferred = (state["transferred"] as? NSNumber)?.int64Value ?? 0
            let total = (state["total"] as? NSNumber)?.int64Value ?? 0
            detail.stringValue = total > 0
                ? "\(ByteCountFormatter.string(fromByteCount: transferred, countStyle: .file)) of \(ByteCountFormatter.string(fromByteCount: total, countStyle: .file))"
                : "Preparing download…"
        case "staging": heading.stringValue = "Preparing update…"; detail.stringValue = "Vestry \(version) is being prepared for installation."
        case "ready": heading.stringValue = "Ready to Install"; detail.stringValue = "Vestry \(version) will be installed when you relaunch or quit."
        case "draining": heading.stringValue = "Preparing to restart…"; detail.stringValue = "Waiting for your current work to finish."
        case "handing-off": heading.stringValue = "Installing update…"; detail.stringValue = "Vestry will reopen when installation is complete."
        case "failed": heading.stringValue = "Could not update Vestry"; detail.stringValue = "Please try again."
        default: heading.stringValue = "You’re up to date!"; detail.stringValue = "You’re using the latest version of Vestry (\(current))."
        }
        if let message = message["message"] as? String { detail.stringValue = message }
        progress.isIndeterminate = !["downloading", "ready"].contains(phase)
        progress.doubleValue = phase == "ready" ? 100 : (state["percent"] as? Double ?? 0)
        if progress.isIndeterminate { progress.startAnimation(nil) } else { progress.stopAnimation(nil) }
        downloadPreference?.state = message["autoDownload"] as? Bool == true ? .on : .off
        controls.forEach { $0.isEnabled = true }
        window.standardWindowButton(.closeButton)?.isEnabled = !["draining", "handing-off"].contains(phase)
        if let show = message["show"] as? String {
            if show == "foreground" {
                NSApp.activate(ignoringOtherApps: true)
                window.makeKeyAndOrderFront(nil)
            } else { window.orderFront(nil) }
        }
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.accessory)
let delegate = UpdateWindow()
app.delegate = delegate
app.run()
