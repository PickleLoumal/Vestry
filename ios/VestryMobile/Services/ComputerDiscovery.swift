import Foundation
import dnssd

/// Resolve only the already paired Mac. System Bonjour owns mDNS and changing
/// Wi-Fi addresses; URLSession retains HTTP, TLS pinning and connection reuse.
@MainActor
enum ComputerDiscovery {
    static func resolve(_ credentials: VestryCredentials) async throws -> VestryCredentials {
        guard let pin = credentials.certificateSHA256 else { return credentials }
        let lookup = Lookup()
        let url = try await lookup.resolve(name: "vestry-" + pin.lowercased().prefix(32))
        var resolved = credentials
        resolved.baseURL = url
        return resolved
    }

    @MainActor
    private final class Lookup {
        var reference: DNSServiceRef?
        var continuation: CheckedContinuation<URL, Error>?
        var timeout: Task<Void, Never>?

        func resolve(name: String) async throws -> URL {
            try Task.checkCancellation()
            return try await withTaskCancellationHandler {
                try await withCheckedThrowingContinuation { continuation in
                    self.continuation = continuation
                    let error = DNSServiceResolve(&reference, 0, 0, name, "_vestry-ledger._tcp", "local.",
                        { _, _, _, error, _, host, port, _, _, context in
                            let lookup = Unmanaged<Lookup>.fromOpaque(context!).takeUnretainedValue()
                            let hostname = host.map { String(cString: $0) }
                            MainActor.assumeIsolated {
                                guard error == kDNSServiceErr_NoError, let hostname else {
                                    lookup.finish(.failure(DiscoveryError.unavailable(error)))
                                    return
                                }
                                var parts = URLComponents()
                                parts.scheme = "https"
                                parts.host = hostname
                                parts.port = Int(UInt16(bigEndian: port))
                                guard let url = parts.url else {
                                    lookup.finish(.failure(VestryAPIClient.APIError.invalidURL))
                                    return
                                }
                                lookup.finish(.success(url))
                            }
                        }, Unmanaged.passUnretained(self).toOpaque())
                    guard error == kDNSServiceErr_NoError, let reference else {
                        finish(.failure(DiscoveryError.unavailable(error)))
                        return
                    }
                    let queueError = DNSServiceSetDispatchQueue(reference, .main)
                    guard queueError == kDNSServiceErr_NoError else {
                        finish(.failure(DiscoveryError.unavailable(queueError)))
                        return
                    }
                    timeout = Task {
                        do { try await Task.sleep(for: .seconds(4)) }
                        catch { return }
                        finish(.failure(DiscoveryError.offline))
                    }
                }
            } onCancel: {
                Task { @MainActor in self.finish(.failure(CancellationError())) }
            }
        }

        func finish(_ result: Result<URL, Error>) {
            guard let continuation else { return }
            self.continuation = nil
            timeout?.cancel()
            timeout = nil
            if let reference { DNSServiceRefDeallocate(reference) }
            reference = nil
            continuation.resume(with: result)
        }
    }

    private enum DiscoveryError: LocalizedError {
        case unavailable(DNSServiceErrorType)
        case offline
        var errorDescription: String? {
            switch self {
            case .unavailable(let code): "无法发现已绑定电脑（\(code)）；请允许本地网络访问"
            case .offline: "等待已绑定电脑连接同一 Wi-Fi；流水已保存在手机，连接后自动同步"
            }
        }
    }
}
