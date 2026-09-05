import AVFoundation
import CoreImage
import SwiftUI
import Vision
import VisionKit

/// Camera and photo import only deliver text to the existing binding owner.
struct PairingQRScanner: View {
    @Environment(\.dismiss) private var dismiss
    @Environment(\.scenePhase) private var scenePhase
    @State private var ready = false
    @State private var errorMessage: String?
    let onScan: (String) -> Void

    var body: some View {
        NavigationStack {
            Group {
                if let errorMessage {
                    ContentUnavailableView {
                        Label("暂时无法扫码", systemImage: "camera")
                    } description: {
                        Text(errorMessage)
                    } actions: {
                        Button("返回绑定") { dismiss() }
                    }
                } else if ready && scenePhase == .active {
                    CameraReader { result in
                        switch result {
                        case let .success(text): onScan(text); dismiss()
                        case let .failure(error): errorMessage = error.localizedDescription
                        }
                    }
                    .ignoresSafeArea(edges: .bottom)
                } else {
                    ProgressView("正在打开相机…")
                }
            }
            .navigationTitle("扫描电脑上的二维码")
            .navigationBarTitleDisplayMode(.inline)
            .toolbar {
                ToolbarItem(placement: .cancellationAction) {
                    Button("取消") { dismiss() }
                }
            }
        }
        .task {
            guard DataScannerViewController.isSupported else {
                errorMessage = "此设备无法使用实时扫码，请返回并选择「从二维码图片识别」。"
                return
            }
            let allowed = await AVCaptureDevice.requestAccess(for: .video)
            guard !Task.isCancelled else { return }
            guard allowed, DataScannerViewController.isAvailable else {
                errorMessage = "请在系统设置中允许 Vestry 使用相机，或返回后从二维码图片识别。"
                return
            }
            ready = true
        }
    }
}

private struct CameraReader: UIViewControllerRepresentable {
    let onResult: (Result<String, Error>) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(onResult: onResult) }

    func makeUIViewController(context: Context) -> DataScannerViewController {
        let scanner = DataScannerViewController(
            recognizedDataTypes: [.barcode(symbologies: [.qr])],
            qualityLevel: .accurate,
            isHighFrameRateTrackingEnabled: false,
            isHighlightingEnabled: true
        )
        scanner.delegate = context.coordinator
        return scanner
    }

    func updateUIViewController(_ scanner: DataScannerViewController, context: Context) {
        guard !context.coordinator.completed, !scanner.isScanning else { return }
        do { try scanner.startScanning() }
        catch {
            // Avoid publishing SwiftUI state from a representable update.
            let coordinator = context.coordinator
            Task { @MainActor in coordinator.finish(.failure(error), scanner: scanner) }
        }
    }

    static func dismantleUIViewController(_ scanner: DataScannerViewController, coordinator: Coordinator) {
        coordinator.completed = true
        scanner.stopScanning()
        scanner.delegate = nil
    }

    @MainActor
    final class Coordinator: NSObject, DataScannerViewControllerDelegate {
        var completed = false
        let onResult: (Result<String, Error>) -> Void
        init(onResult: @escaping (Result<String, Error>) -> Void) { self.onResult = onResult }

        func finish(_ result: Result<String, Error>, scanner: DataScannerViewController) {
            guard !completed else { return }
            completed = true
            scanner.stopScanning()
            onResult(result)
        }

        func dataScanner(_ scanner: DataScannerViewController,
                         didAdd addedItems: [RecognizedItem], allItems: [RecognizedItem]) {
            for case let .barcode(barcode) in addedItems {
                if let text = barcode.payloadStringValue {
                    finish(.success(text), scanner: scanner)
                    return
                }
            }
        }

        func dataScanner(_ scanner: DataScannerViewController,
                         becameUnavailableWithError error: DataScannerViewController.ScanningUnavailable) {
            finish(.failure(error), scanner: scanner)
        }
    }
}

enum PairingQRImage {
    /// Run away from the main actor; the image never leaves the device.
    static func decode(_ data: Data) throws -> String {
        guard let image = CIImage(data: data, options: [.applyOrientationProperty: true]),
              let detector = CIDetector(ofType: CIDetectorTypeQRCode, context: nil,
                                        options: [CIDetectorAccuracy: CIDetectorAccuracyHigh])
        else { throw ImageError.noUniquePairing }
        let codes = detector.features(in: image).compactMap { $0 as? CIQRCodeFeature }
        let candidates = Set(codes.compactMap(\.messageString)
            .filter { (try? ComputerPairing.decode($0)) != nil })
        guard candidates.count == 1, let text = candidates.first else {
            throw ImageError.noUniquePairing
        }
        return text
    }

    enum ImageError: LocalizedError {
        case noUniquePairing
        var errorDescription: String? { "请选择一张只包含一个 Vestry 绑定二维码的清晰图片。" }
    }
}
