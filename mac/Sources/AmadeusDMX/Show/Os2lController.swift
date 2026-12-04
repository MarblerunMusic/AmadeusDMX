import Foundation
import Network
import SwiftUI

@MainActor
final class Os2lController: ObservableObject {
    @Published var enabled = UserDefaults.standard.bool(forKey: "os2lEnabled") {
        didSet {
            UserDefaults.standard.set(enabled, forKey: "os2lEnabled")
            configure()
        }
    }
    @Published private(set) var status = "OS2L: off"
    private(set) var direct = UserDefaults.standard.bool(forKey: "os2lDirect")
    private(set) var address = UserDefaults.standard.string(forKey: "os2lAddress") ?? "127.0.0.1"
    private(set) var port = UserDefaults.standard.string(forKey: "os2lPort") ?? "10001"
    private weak var stage: StageController?
    private var network: Os2lNetwork?

    func attach(_ stage: StageController) {
        self.stage = stage
        configure()
    }

    func stop() {
        let old = network
        network = nil
        old?.stop()
        status = "OS2L: off"
    }

    func apply(direct: Bool, address: String, port: String) -> String? {
        let address = address.trimmingCharacters(in: .whitespacesAndNewlines)
        let port = port.trimmingCharacters(in: .whitespacesAndNewlines)
        guard IPv4Address(address) != nil || IPv6Address(address) != nil,
              let number = UInt16(port), number > 0 else {
            return "Enter a valid local IP address and a port from 1 to 65535."
        }
        self.direct = direct
        self.address = address
        self.port = port
        UserDefaults.standard.set(direct, forKey: "os2lDirect")
        UserDefaults.standard.set(address, forKey: "os2lAddress")
        UserDefaults.standard.set(port, forKey: "os2lPort")
        configure()
        return nil
    }

    private func configure() {
        stop()
        guard enabled, let stage else { return }
        guard !direct || ((IPv4Address(address) != nil || IPv6Address(address) != nil) &&
                          UInt16(port).map({ $0 > 0 }) == true) else {
            status = "OS2L: invalid direct address or port; check OS2L settings."
            return
        }
        let net = Os2lNetwork(direct: direct, address: address, port: UInt16(port) ?? 0)
        network = net
        net.onStatus = { [weak self, weak net] text in
            Task { @MainActor in
                guard let self, let net, self.network === net else { return }
                self.status = text
            }
        }
        net.onButton = { [weak self, weak net, weak stage] name in
            Task { @MainActor in
                guard let self, let net, self.network === net,
                      name.lowercased().hasPrefix("amadeus ") else { return }
                let raw = String(name.dropFirst("Amadeus ".count)).trimmingCharacters(in: .whitespacesAndNewlines).lowercased()
                if let scene = WallScene(rawValue: raw) { stage?.wallScene = scene }
            }
        }
        net.start()
    }
}

private final class Os2lNetwork {
    var onButton: ((String) -> Void)?
    var onStatus: ((String) -> Void)?
    private static let serialQueue = DispatchQueue(label: "amadeus.os2l")
    private let queue = Os2lNetwork.serialQueue
    private var listener: NWListener?
    private var client: NWConnection?
    private let direct: Bool
    private let address: String
    private let port: UInt16

    init(direct: Bool, address: String, port: UInt16) {
        self.direct = direct
        self.address = address
        self.port = port
    }

    func start() {
        queue.async { [self] in
            do {
                let parameters = NWParameters.tcp
                if direct {
                    parameters.requiredLocalEndpoint = .hostPort(host: NWEndpoint.Host(address), port: NWEndpoint.Port(rawValue: port)!)
                }
                let listener = try NWListener(using: parameters)
                self.listener = listener
                if !direct { listener.service = NWListener.Service(name: "Amadeus DMX", type: "_os2l._tcp") }
                listener.serviceRegistrationUpdateHandler = { [weak self] change in
                    guard let self else { return }
                    switch change {
                    case .add:
                        if self.client == nil { self.onStatus?("OS2L: waiting for VirtualDJ") }
                    case .remove:
                        self.onStatus?("OS2L discovery was removed from the network.")
                    @unknown default: break
                    }
                }
                listener.stateUpdateHandler = { [weak self] state in
                    switch state {
                    case .ready:
                        if let self, self.direct { self.onStatus?("OS2L: listening on \(self.address):\(self.port)") }
                    case .waiting(let error), .failed(let error):
                        self?.onStatus?("OS2L listener: \(error.localizedDescription)")
                    default: break
                    }
                }
                listener.newConnectionHandler = { [weak self] connection in
                    guard let self, self.client == nil else { connection.cancel(); return }
                    self.client = connection
                    connection.start(queue: self.queue)
                    self.onStatus?("OS2L: sender connected")
                    self.receive(connection, parser: Os2lParser())
                }
                onStatus?(direct ? "OS2L: starting listener…" : "OS2L: starting discovery…")
                listener.start(queue: queue)
            } catch {
                onStatus?("OS2L could not start: \(error.localizedDescription)")
            }
        }
    }

    func stop() {
        queue.async { [self] in
            client?.cancel()
            client = nil
            listener?.cancel()
            listener = nil
        }
    }

    private func receive(_ connection: NWConnection, parser: Os2lParser) {
        connection.receive(minimumIncompleteLength: 1, maximumLength: 4096) { [weak self] data, _, complete, error in
            guard let self, self.client === connection else { return }
            do {
                if let data { try parser.append(data) { self.onButton?($0) } }
                if let error { throw error }
                if complete {
                    if parser.incomplete { throw Os2lError.message("Incomplete OS2L message.") }
                    self.disconnect(connection, status: self.direct ? "OS2L: listening on \(self.address):\(self.port)" : "OS2L: waiting for VirtualDJ")
                } else {
                    self.receive(connection, parser: parser)
                }
            } catch {
                self.disconnect(connection, status: "OS2L connection: \(error.localizedDescription)")
            }
        }
    }

    private func disconnect(_ connection: NWConnection, status: String) {
        connection.cancel()
        client = nil
        onStatus?(status)
    }
}

struct Os2lSettingsView: View {
    @ObservedObject var os2l: Os2lController
    @Environment(\.dismiss) private var dismiss
    @State private var direct: Bool
    @State private var address: String
    @State private var port: String
    @State private var error = ""

    init(os2l: Os2lController) {
        self.os2l = os2l
        _direct = State(initialValue: os2l.direct)
        _address = State(initialValue: os2l.address)
        _port = State(initialValue: os2l.port)
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            Text("OS2L connection settings").font(.headline)
            Toggle("Use direct address instead of automatic discovery", isOn: $direct)
            TextField("Local listening IP address", text: $address)
            TextField("Listening port", text: $port)
            Text("Use 127.0.0.1 for a splitter on this computer. Use a local network address for another computer.")
                .font(.caption).foregroundStyle(.secondary)
            Text("OS2L is unauthenticated. Anyone who can reach this address can change the LED wall.")
                .font(.caption).foregroundStyle(.secondary)
            if !error.isEmpty { Text(error).foregroundStyle(.orange) }
            HStack {
                Spacer()
                Button("Cancel") { dismiss() }
                Button("Apply") {
                    if let problem = os2l.apply(direct: direct, address: address, port: port) { error = problem }
                    else { dismiss() }
                }
                .keyboardShortcut(.defaultAction)
            }
        }
        .padding()
        .frame(width: 420)
    }
}

private enum Os2lError: LocalizedError {
    case message(String)
    var errorDescription: String? {
        if case .message(let text) = self { return text }
        return nil
    }
}

private final class Os2lParser {
    private var bytes: [UInt8] = []
    private var depth = 0
    private var quoted = false
    private var escaped = false
    var incomplete: Bool { depth != 0 }

    func append(_ data: Data, button: (String) -> Void) throws {
        for b in data {
            if depth == 0 {
                if [32, 9, 10, 13].contains(b) { continue }
                guard b == 123 else { throw Os2lError.message("Expected an OS2L JSON object.") }
            }
            bytes.append(b)
            guard bytes.count <= 16384 else { throw Os2lError.message("OS2L message is too large.") }
            if quoted {
                if escaped { escaped = false }
                else if b == 92 { escaped = true }
                else if b == 34 { quoted = false }
            } else if b == 34 { quoted = true }
            else if b == 123 { depth += 1 }
            else if b == 125 { depth -= 1 }
            if depth == 0 {
                let object: Any
                do { object = try JSONSerialization.jsonObject(with: Data(bytes)) }
                catch { throw Os2lError.message("Invalid OS2L JSON.") }
                bytes.removeAll(keepingCapacity: true)
                guard let json = object as? [String: Any], let event = json["evt"] as? String else {
                    throw Os2lError.message("OS2L event is missing its type.")
                }
                if event == "btn" {
                    guard let name = json["name"] as? String, let state = json["state"] as? String,
                          state == "on" || state == "off" else {
                        throw Os2lError.message("Invalid OS2L button event.")
                    }
                    if state == "on" { button(name) }
                }
            }
        }
    }
}
