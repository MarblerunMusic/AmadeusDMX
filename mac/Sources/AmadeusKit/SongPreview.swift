// The song editor's data: the offline preview, the saved section edits and the genre choice.
import Foundation

public struct SongSection: Codable, Hashable, Sendable {
    public var start: Double
    public var end: Double
    public var name: String

    public init(start: Double, end: Double, name: String) {
        self.start = start
        self.end = end
        self.name = name
    }
}

public struct SongLabel: Codable, Hashable, Sendable {
    public var start: Double
    public var end: Double
    public var text: String

    public init(start: Double, end: Double, text: String) {
        self.start = start
        self.end = end
        self.text = text
    }
}

/// A section as the timeline shows it.
public struct SongRow: Codable, Hashable, Sendable {
    public var start: Double
    public var end: Double
    public var name: String
    public var manual: Bool
    public var label: String?

    public init(start: Double, end: Double, name: String, manual: Bool, label: String? = nil) {
        self.start = start
        self.end = end
        self.name = name
        self.manual = manual
        self.label = label
    }
}

public struct SongEdits: Codable, Hashable, Sendable {
    public var duration: Double
    public var sections: [SongSection]
    public var labels: [SongLabel]?
}

public struct SavedSongEdits: Codable, Hashable, Sendable {
    public var edits: SongEdits
    public var scope: String
}

public struct SongSnapshot: Codable, Hashable, Sendable {
    public var content: String
    public var location: String
    public var duration: Double
    public var saved: SavedSongEdits?

    enum CodingKeys: String, CodingKey { case content, location, duration, saved }

    public func encode(to encoder: Encoder) throws {
        var c = encoder.container(keyedBy: CodingKeys.self)
        try c.encode(content, forKey: .content)
        try c.encode(location, forKey: .location)
        try c.encode(duration, forKey: .duration)
        try c.encode(saved, forKey: .saved)   // the engine wants "saved": null, not a missing key
    }
}

public struct SongPreview: Codable, Sendable {
    public var source: String
    public var duration: Double
    public var peaks: [Float]
    public var sections: [SongRow]
    public var automatic: [SongRow]
    public var beats: [Double]
    public var bars: [Int]
    public var form: String
    public var error: String?
    public var snapshot: SongSnapshot?
    public var grid_status: String

    public static func read(_ command: EngineCommand, path: String) async throws -> SongPreview {
        try await command.json(SongPreview.self, "amadeus.audio.song_preview", [path])
    }

    public var gridText: String {
        let analysis = "Waveform beatgrid: Amadeus analysis"
        return switch grid_status {
        case "virtualdj": "Waveform beatgrid: VirtualDJ."
        case "virtualdj_fluid": "Waveform beatgrid: VirtualDJ (variable tempo)."
        case "missing": "\(analysis) (no VirtualDJ grid found)."
        case "unsupported": "\(analysis) (this VirtualDJ grid is not supported yet)."
        case "stale": "\(analysis) (the VirtualDJ file details do not match)."
        case "ambiguous": "\(analysis) (multiple VirtualDJ entries match)."
        case "invalid": "\(analysis) (the VirtualDJ grid is invalid)."
        default: "\(analysis) (the VirtualDJ database could not be read)."
        }
    }

    public var formText: String {
        switch form {
        case "missing": "Audio analysis is not cached. Prepare this song to see its phrases."
        case "error": "Could not read the song form: \(error ?? "unknown error")"
        default: "Offline section preview uses rules and may differ from the live show."
        }
    }
}

public struct SongRecovery: Codable, Sendable {
    public struct Candidate: Codable, Sendable {
        public var location: String
        public var edits: SongEdits
    }

    public var candidates: [Candidate]
    public var unreadable: Int
}

/// What a change of the saved sections answers (amadeus.audio.song_section_edit).
public struct SongEditResult: Codable, Sendable {
    public var sections: [SongRow]?
    public var saved: SavedSongEdits?
    public var names: [String]?
}


public enum SongEdit {
    private struct Replace: Encodable {
        var snapshot: SongSnapshot
        var expected_rows: [SongRow]
        var sections: [SongSection]
        var labels: [SongLabel]
    }

    private struct Scope: Encodable {
        var snapshot: SongSnapshot
        var expected_rows: [SongRow]
        var scope: String
    }

    private struct Recover: Encodable {
        var snapshot: SongSnapshot
        var expected_rows: [SongRow]
        var candidate: SongRecovery.Candidate
    }

    private struct List: Encodable {
        var snapshot: SongSnapshot
        var recovery = "list"
    }

    private struct Reanalyse: Encodable {
        var snapshot: SongSnapshot
        var selected: [SongRow]
        var analyse = true
        var expected_rows: [SongRow]
        var sections: [SongSection]
        var labels: [SongLabel]
    }

    private static func run<T: Decodable>(_ command: EngineCommand, _ path: String, _ request: some Encodable,
                                          as type: T.Type = SongEditResult.self) async throws -> T {
        try await command.json(T.self, "amadeus.audio.song_section_edit", [path], input: JSONEncoder().encode(request))
    }

    public static func replace(_ command: EngineCommand, path: String, snapshot: SongSnapshot, expected: [SongRow],
                               sections: [SongSection], labels: [SongLabel]) async throws -> SongEditResult {
        try await run(command, path, Replace(snapshot: snapshot, expected_rows: expected, sections: sections, labels: labels))
    }

    public static func scope(_ command: EngineCommand, path: String, snapshot: SongSnapshot, expected: [SongRow],
                             scope: String) async throws -> SongEditResult {
        try await run(command, path, Scope(snapshot: snapshot, expected_rows: expected, scope: scope))
    }

    public static func recoveries(_ command: EngineCommand, path: String, snapshot: SongSnapshot) async throws -> SongRecovery {
        try await run(command, path, List(snapshot: snapshot), as: SongRecovery.self)
    }

    public static func recover(_ command: EngineCommand, path: String, snapshot: SongSnapshot, expected: [SongRow],
                               candidate: SongRecovery.Candidate) async throws -> SongEditResult {
        try await run(command, path, Recover(snapshot: snapshot, expected_rows: expected, candidate: candidate))
    }

    /// The section types the analysis hears in the selected sections.
    public static func reanalyse(_ command: EngineCommand, path: String, snapshot: SongSnapshot, selected: [SongRow],
                                 expected: [SongRow], sections: [SongSection], labels: [SongLabel]) async throws -> [String] {
        let result: SongEditResult = try await run(command, path, Reanalyse(
            snapshot: snapshot, selected: selected, expected_rows: expected, sections: sections, labels: labels))
        guard let names = result.names, names.count == selected.count else {
            throw EngineError("The analysis returned an incomplete answer.")
        }
        return names
    }
}

/// A song's genre: the saved choice and the offline estimate (amadeus.audio.song_genre).
public struct SongGenre: Codable, Hashable, Sendable {
    public var content: String
    public var choice: String?
    public var source: String
    public var genres: [String]
    public var estimate: String?
    public var estimate_state: String
    public var estimate_error: String?
    public var identity: String

    public struct Result: Codable, Sendable {
        public var path: String
        public var snapshot: SongGenre?
        public var error: String?
    }

    public func automaticLabel(_ title: (String) -> String) -> String {
        switch estimate_state {
        case "detected": "Automatic (estimate: \(title(estimate ?? "")))"
        case "unknown": "Automatic (genre unknown)"
        case "missing": "Automatic (not analysed)"
        default: "Automatic (estimate unavailable)"
        }
    }

    public var help: String {
        var lines: [String] = []
        if source == "legacy" { lines.append("This choice comes from an older filename-based override.") }
        if source == "auto" { lines.append("This offline estimate may differ from the live show's genre.") }
        if let estimate_error { lines.append(estimate_error) }
        return lines.joined(separator: "\n")
    }

    private struct Change: Encodable {
        struct Expected: Encodable {
            var content: String
            var choice: String?
            var source: String

            enum CodingKeys: String, CodingKey { case content, choice, source }

            func encode(to encoder: Encoder) throws {
                var c = encoder.container(keyedBy: CodingKeys.self)
                try c.encode(content, forKey: .content)
                try c.encode(choice, forKey: .choice)
                try c.encode(source, forKey: .source)
            }
        }

        var choice: String?
        var expected: Expected

        enum CodingKeys: String, CodingKey { case action, choice, expected }

        func encode(to encoder: Encoder) throws {
            var c = encoder.container(keyedBy: CodingKeys.self)
            try c.encode("change", forKey: .action)
            try c.encode(choice, forKey: .choice)   // null: back to automatic
            try c.encode(expected, forKey: .expected)
        }
    }

    public static func changeRequest(_ choice: String?, expected: SongGenre) throws -> Data {
        try JSONEncoder().encode(Change(choice: choice, expected: .init(
            content: expected.content, choice: expected.choice, source: expected.source)))
    }

    public static func read(_ command: EngineCommand, path: String) async throws -> SongGenre {
        try await command.json(SongGenre.self, "amadeus.audio.song_genre", [path],
                               input: Data(#"{"action":"read"}"#.utf8))
    }

    public static func change(_ command: EngineCommand, path: String, to choice: String?,
                              expected: SongGenre) async throws -> SongGenre {
        try await command.json(SongGenre.self, "amadeus.audio.song_genre", [path],
                               input: changeRequest(choice, expected: expected))
    }

    /// Many songs with one worker: `received` gets each answer as it comes.
    public static func readBatch(_ command: EngineCommand, paths: [String],
                                 received: @escaping @Sendable (Result) -> Void) async throws {
        guard !paths.isEmpty else { return }
        let output = try await command.run("amadeus.audio.song_genre", ["--batch"], input: JSONEncoder().encode(paths)) { line in
            if let result = try? JSONDecoder().decode(Result.self, from: Data(line.utf8)) { received(result) }
        }
        try Task.checkCancellation()
        guard output.code == 0 else { throw EngineError("Genre reader failed: \(output.failure)") }
    }
}
