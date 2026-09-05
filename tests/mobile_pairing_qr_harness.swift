import Foundation

/// Run on iOS Simulator with the real Core Image QR decoder and binding parser.
/// Arguments: pairing JSON, generated QR PNG, image without a QR.
@main
struct PairingQRHarness {
    static func main() throws {
        let args = CommandLine.arguments
        let expected = try ComputerPairing.decode(String(contentsOfFile: args[1], encoding: .utf8))
        let text = try PairingQRImage.decode(Data(contentsOf: URL(fileURLWithPath: args[2])))
        let actual = try ComputerPairing.decode(text)
        precondition(actual.baseURL == expected.baseURL)
        precondition(actual.accessToken == expected.accessToken)
        precondition(actual.certificateSHA256 == expected.certificateSHA256)
        precondition(actual.actor == expected.actor)
        precondition(actual.computerName == expected.computerName)
        for invalid in ["https://example.com", "{}", String(repeating: "x", count: 16_385),
                        text.replacingOccurrences(of: "https://", with: "http://")] {
            precondition((try? ComputerPairing.decode(invalid)) == nil)
        }
        let blank = try Data(contentsOf: URL(fileURLWithPath: args[3]))
        precondition((try? PairingQRImage.decode(blank)) == nil)
        print("PASS: iOS QR round-trip, complete binding identity, invalid payloads, no-code image")
    }
}
