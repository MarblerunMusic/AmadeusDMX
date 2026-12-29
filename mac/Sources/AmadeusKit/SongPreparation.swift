// Preparing songs offline, one step at a time: audio analysis and instrument separation, without a light show.
import Foundation
import Observation

public enum SongJobKind: String, Sendable {
    case audio, instruments, modelDownload

    public var module: String {
        switch self {
        case .audio: "amadeus.audio.prepare_analysis"
        case .instruments: "amadeus.audio.prepare_instruments"
        case .modelDownload: "amadeus.audio.download_separation_model"
        }
    }
}

public enum SongJobState: Sendable { case queued, running, complete, failed, cancelled }

public struct SongJob: Identifiable, Sendable {
    public let id: Int
    public var path: String
    public var kind: SongJobKind
    public var state = SongJobState.queued
    public var error: String?
    public var stage: String?
    public var percent: Int?
    /// The engine could not give the song an ID: its choices and caches don't follow the file.
    public var untagged = false

    public init(id: Int, path: String, kind: SongJobKind) {
        self.id = id
        self.path = path
        self.kind = kind
    }

    public var stageText: String {
        let numbered = percent.map { "\($0)%" } ?? ""
        switch stage {
        case "audio_scan": return "Reading audio for analysis: \(numbered)"
        case "audio_finishing": return "Finishing audio analysis…"
        case "instruments": return "Separating instruments: ~\(numbered)"
        case "instruments_finishing": return "Saving separated instruments…"
        case "instruments_restart": return "Restarting separation on the processor…"
        default:
            switch kind {
            case .audio: return "Loading audio for analysis…"
            case .instruments: return "Loading instrument separation…"
            case .modelDownload: return "Downloading the instrument model…"
            }
        }
    }
}

public enum PreparationLine: Equatable, Sendable {
    case other
    case invalid
    case progress(stage: String, percent: Int?)

    public static let invalidMessage = "The preparation worker returned invalid progress."

    public static func parse(_ line: String) -> PreparationLine {
        guard line.hasPrefix("AMADEUS_PREPARATION ") else { return .other }
        let parts = line.split(separator: " ", omittingEmptySubsequences: false).map(String.init)
        guard parts.count == 3 else { return .invalid }
        switch parts[1] {
        case "audio_scan", "instruments":
            guard !parts[2].isEmpty, parts[2].allSatisfy(\.isNumber), let n = Int(parts[2]), n <= 100 else { return .invalid }
            return .progress(stage: parts[1], percent: n)
        case "untagged", "audio_loading", "audio_finishing", "instruments_loading", "instruments_finishing", "instruments_restart":
            return parts[2] == "-" ? .progress(stage: parts[1], percent: nil) : .invalid
        default:
            return .invalid
        }
    }
}

@MainActor @Observable
public final class SongPreparationQueue {
    public typealias Runner = @Sendable (SongJob, EngineJob, @escaping @Sendable (String) -> Void) async throws -> EngineOutput

    public private(set) var jobs: [SongJob] = []
    public private(set) var isRunning = false
    public private(set) var wasStopped = false
    @ObservationIgnored public var onFinished: (() -> Void)?
    @ObservationIgnored private var runner: Runner?
    @ObservationIgnored private var current: EngineJob?
    @ObservationIgnored private var generation = 0

    public init() {}

    public static func runner(_ command: EngineCommand) -> Runner {
        { job, process, line in
            try await command.run(job.kind.module, job.kind == .modelDownload ? [] : [job.path], job: process, onLine: line)
        }
    }

    public var canRetry: Bool { !isRunning && jobs.contains { $0.state == .failed || $0.state == .cancelled } }
    public var running: SongJob? { jobs.first { $0.state == .running } }
    public var completed: Int { jobs.filter { $0.state == .complete }.count }
    public var failed: Int { jobs.filter { $0.state == .failed }.count }

    /// Every step of one song, then the next song. Does nothing while the queue runs.
    public func start(_ paths: [String], kinds: [SongJobKind], runner: @escaping Runner) {
        var seen = Set<String>()
        var next: [SongJob] = []
        for path in paths where seen.insert(path).inserted {
            for kind in kinds { next.append(SongJob(id: next.count, path: path, kind: kind)) }
        }
        begin(next, runner)
    }

    public func downloadModel(runner: @escaping Runner) {
        begin([SongJob(id: 0, path: "", kind: .modelDownload)], runner)
    }

    public func retryUnfinished() {
        guard canRetry, let runner else { return }
        var next = jobs
        for i in next.indices where next[i].state == .failed || next[i].state == .cancelled {
            next[i].state = .queued
            next[i].error = nil
            next[i].stage = nil
            next[i].percent = nil
        }
        begin(next, runner)
    }

    /// Kills the current worker before it returns: a show can start right after.
    public func stop() {
        guard isRunning else { return }
        generation += 1
        current?.stop()
        current = nil
        for i in jobs.indices where jobs[i].state == .queued || jobs[i].state == .running { jobs[i].state = .cancelled }
        isRunning = false
        wasStopped = true
        onFinished?()
    }

    private func begin(_ next: [SongJob], _ runner: @escaping Runner) {
        guard !isRunning, !next.isEmpty else { return }
        self.runner = runner
        jobs = next
        isRunning = true
        wasStopped = false
        generation += 1
        let generation = generation
        Task { await run(generation, runner) }
    }

    private func run(_ generation: Int, _ runner: Runner) async {
        for i in jobs.indices {
            guard generation == self.generation else { return }
            guard jobs[i].state == .queued else { continue }
            jobs[i].state = .running
            let job = jobs[i], process = EngineJob()
            current = process
            var error: String?
            var untagged = false
            do {
                let output = try await runner(job, process) { [weak self] line in
                    // the main queue keeps the lines in order
                    DispatchQueue.main.async { MainActor.assumeIsolated { self?.progress(line, job: i, generation: generation) } }
                }
                let lines = output.stdout.split(whereSeparator: \.isNewline).map { PreparationLine.parse(String($0)) }
                untagged = lines.contains(.progress(stage: "untagged", percent: nil))
                if output.code != 0 { error = output.failure }
                else if lines.contains(.invalid) { error = PreparationLine.invalidMessage }
            } catch let thrown {
                error = thrown.localizedDescription
            }
            guard generation == self.generation else { return }
            current = nil
            jobs[i].untagged = jobs[i].untagged || untagged
            jobs[i].error = error
            jobs[i].state = error == nil ? .complete : .failed
        }
        isRunning = false
        onFinished?()
    }

    private func progress(_ line: String, job i: Int, generation: Int) {
        guard generation == self.generation, jobs.indices.contains(i), jobs[i].state == .running,
              case let .progress(stage, percent) = PreparationLine.parse(line), stage != "untagged" else { return }
        jobs[i].stage = stage
        jobs[i].percent = percent
    }

    /// The line under the song list.
    public var statusText: String {
        let model = jobs.first?.kind == .modelDownload
        var lines: [String] = []
        if isRunning, let job = running {
            if model { return job.stageText }
            let file = (job.path as NSString).lastPathComponent
            let step = job.kind == .audio ? "Audio analysis" : "Instruments"
            return "Preparing step \(job.id + 1) of \(jobs.count): \(file) — \(step)\n\(job.stageText)"
        }
        if jobs.isEmpty {
            return "Prepare songs offline without generating a light show. Instrument caches use about 11 MB per minute, plus working space and decoded copies."
        }
        if model {
            lines.append(wasStopped ? "Model download stopped." : failed > 0 ? "Model download failed." : "Instrument model downloaded.")
        } else {
            lines.append("Song preparation \(wasStopped ? "stopped" : "finished"): \(completed) steps completed, \(failed) failed.")
        }
        let untagged = Set(jobs.filter(\.untagged).map(\.path)).count
        if untagged > 0 {
            lines.append("\(untagged) \(untagged == 1 ? "song" : "songs") could not be given a song ID; their choices and caches are lost if the file is moved or edited.")
        }
        if let last = jobs.last(where: { $0.error != nil }), let error = last.error {
            lines.append("Last error\(last.path.isEmpty ? "" : " in " + (last.path as NSString).lastPathComponent): \(error)")
        }
        return lines.joined(separator: "\n")
    }
}

/// What is already cached for a song (amadeus.audio.preparation_status).
public struct SongStatus: Codable, Sendable {
    public var path: String
    public var analysis: String
    public var stems: String
    public var error: String?

    public static func label(_ kind: SongJobKind, _ cached: String?, _ job: SongJobState?) -> String {
        let name = kind == .audio ? "Audio analysis" : "Instruments"
        let state: String = switch job {
        case .queued?: "Queued"
        case .running?: "Analysing…"
        case .failed?: "Error"
        case .cancelled?: "Stopped"
        case .complete?, nil:
            switch job == .complete ? "cached" : cached {
            case "cached": "Cached"
            case "missing": "Not cached"
            case "error": "Error"
            case "incomplete": "Incomplete cache — prepare again"
            case "stale": "Out of date — prepare again"
            case "unreadable": "Cannot open the file"
            default: "Checking…"
            }
        }
        return "\(name): \(state)"
    }

    public static func read(_ command: EngineCommand, paths: [String]) async throws -> [SongStatus] {
        try await command.json([SongStatus].self, "amadeus.audio.preparation_status", input: JSONEncoder().encode(paths))
    }
}

/// How much room preparing will take (amadeus.audio.preparation_storage).
public struct SongStorage: Codable, Sendable {
    public struct File: Codable, Sendable {
        public var path: String
        public var stem_bytes: Int64?
        public var error: String?
    }

    public var files: [File]
    public var free_bytes: Int64?
    public var free_error: String?

    public static func read(_ command: EngineCommand, paths: [String]) async throws -> SongStorage {
        try await command.json(SongStorage.self, "amadeus.audio.preparation_storage", input: JSONEncoder().encode(paths))
    }

    static func size(_ bytes: Int64) -> String {
        bytes >= 1_000_000_000 ? String(format: "%.2f GB", Double(bytes) / 1e9) : String(format: "%.2f MB", Double(bytes) / 1e6)
    }

    /// The text of the confirmation before preparing.
    public func message(songs: Int, instruments: Bool) -> String {
        var lines = ["Preparing \(songs) unique \(songs == 1 ? "song" : "songs")."]
        if instruments {
            let known = files.compactMap(\.stem_bytes)
            let total = known.reduce(0, +)
            lines.append("Estimated additional instrument cache: \(Self.size(total)).")
            if known.count < files.count { lines.append("The size is unknown for \(files.count - known.count) of them.") }
            if let free_bytes, total > free_bytes { lines.append("The estimated instrument cache alone exceeds the available space.") }
        }
        if let free_bytes { lines.append("Available on the cache drive: \(Self.size(free_bytes)).") }
        else { lines.append("Available cache space could not be checked: \(free_error ?? "unknown error")") }
        lines.append("Audio analysis, decoded copies, temporary files and model downloads need additional space. These figures are estimates, not a guarantee.")
        let errors = files.filter { $0.error != nil }
        for file in errors.prefix(3) { lines.append("\((file.path as NSString).lastPathComponent): \(file.error ?? "")") }
        if errors.count > 3 { lines.append("And \(errors.count - 3) more.") }
        return lines.joined(separator: "\n\n")
    }
}
