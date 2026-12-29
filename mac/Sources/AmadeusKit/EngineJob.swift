// One run of an engine module (python -B -m …), which can be stopped with everything it started.
import Foundation

public struct EngineOutput: Sendable {
    public var code: Int32
    public var stdout: String
    public var stderr: String

    public init(code: Int32, stdout: String, stderr: String) {
        self.code = code
        self.stdout = stdout
        self.stderr = stderr
    }

    /// What went wrong: the last line of stderr, else of stdout.
    public var failure: String {
        for text in [stderr, stdout] {
            let lines = text.split(whereSeparator: \.isNewline).map { $0.trimmingCharacters(in: .whitespaces) }
            if let line = lines.last(where: { !$0.isEmpty && !$0.hasPrefix("AMADEUS_PREPARATION ") }) { return line }
        }
        return "Worker exited with code \(code)."
    }
}

public struct EngineError: LocalizedError, Sendable {
    public var message: String
    public init(_ message: String) { self.message = message }
    public var errorDescription: String? { message }
}

public struct EngineCommand: Sendable {
    public var python: URL
    public var directory: URL
    public var environment: [String: String]

    public init(_ workspace: Workspace) {
        python = workspace.python
        directory = workspace.root
        environment = ProcessInfo.processInfo.environment.merging(workspace.environment) { _, new in new }
        environment["PYTHONIOENCODING"] = "utf-8"
    }

    /// Run a module to its end. A non-zero exit is not thrown: see `EngineOutput.code`.
    public func run(_ module: String, _ arguments: [String] = [], input: Data? = nil, job: EngineJob = EngineJob(),
                    onLine: (@Sendable (String) -> Void)? = nil) async throws -> EngineOutput {
        try await withTaskCancellationHandler {
            try await job.run(self, ["-B", "-m", module] + arguments, input: input, onLine: onLine)
        } onCancel: {
            job.stop()
        }
    }

    /// Run a module that answers with one JSON value, and decode it.
    public func json<T: Decodable>(_ type: T.Type, _ module: String, _ arguments: [String] = [],
                                   input: Data? = nil, job: EngineJob = EngineJob()) async throws -> T {
        let output = try await run(module, arguments, input: input, job: job)
        try Task.checkCancellation()
        guard output.code == 0 else { throw EngineError(output.failure) }
        return try JSONDecoder().decode(T.self, from: Data(output.stdout.utf8))
    }
}

public final class EngineJob: @unchecked Sendable {
    private let lock = NSLock()
    private var process: Process?
    private var stopped = false

    public init() {}

    func run(_ command: EngineCommand, _ arguments: [String], input: Data?,
             onLine: (@Sendable (String) -> Void)?) async throws -> EngineOutput {
        let process = Process()
        process.executableURL = command.python
        process.arguments = arguments
        process.currentDirectoryURL = command.directory
        process.environment = command.environment
        let out = Pipe(), err = Pipe(), stdin = Pipe()
        process.standardOutput = out
        process.standardError = err
        process.standardInput = stdin
        // a worker that exits without reading its input must not take the app down with SIGPIPE
        _ = fcntl(stdin.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
        try start(process)

        async let stdout = Self.read(out.fileHandleForReading, onLine: onLine)
        async let stderr = Self.read(err.fileHandleForReading, onLine: nil)
        let writer = stdin.fileHandleForWriting
        DispatchQueue.global().async {
            if let input { try? writer.write(contentsOf: input) }
            try? writer.close()
        }
        let text = await (stdout, stderr)
        process.waitUntilExit()   // both pipes are closed: it has ended or is ending
        let code = finish(process)
        return EngineOutput(code: code, stdout: text.0, stderr: text.1)
    }

    private func start(_ process: Process) throws {
        lock.lock(); defer { lock.unlock() }
        if stopped { throw CancellationError() }
        try process.run()
        self.process = process
    }

    private func finish(_ process: Process) -> Int32 {
        lock.lock(); defer { lock.unlock() }
        self.process = nil
        return process.terminationReason == .exit ? process.terminationStatus : -process.terminationStatus
    }

    /// Kill the worker and what it started (ffmpeg, the separation process). Safe to call more than once.
    public func stop() {
        lock.lock(); defer { lock.unlock() }
        stopped = true
        if let process, process.isRunning { Self.killTree(process.processIdentifier) }
    }

    private static func killTree(_ pid: pid_t) {
        kill(pid, SIGSTOP)   // so it starts nothing new while its children are looked up
        for child in children(pid) { killTree(child) }
        kill(pid, SIGKILL)
    }

    private static func children(_ pid: pid_t) -> [pid_t] {
        let process = Process(), out = Pipe()
        process.executableURL = URL(fileURLWithPath: "/usr/bin/pgrep")
        process.arguments = ["-P", String(pid)]
        process.standardOutput = out
        guard (try? process.run()) != nil else { return [] }
        let data = out.fileHandleForReading.readDataToEndOfFile()
        process.waitUntilExit()
        return String(decoding: data, as: UTF8.self).split(whereSeparator: \.isNewline).compactMap { pid_t($0) }
    }

    private static func read(_ handle: FileHandle, onLine: (@Sendable (String) -> Void)?) async -> String {
        await withCheckedContinuation { continuation in
            DispatchQueue.global().async {
                var all = Data(), pending = Data()
                while case let chunk = handle.availableData, !chunk.isEmpty {
                    all.append(chunk)
                    guard let onLine else { continue }
                    pending.append(chunk)
                    while let end = pending.firstIndex(of: 10) {
                        onLine(String(decoding: pending[pending.startIndex..<end], as: UTF8.self)
                            .trimmingCharacters(in: .newlines))
                        pending = Data(pending[pending.index(after: end)...])
                    }
                }
                continuation.resume(returning: String(decoding: all, as: UTF8.self))
            }
        }
    }
}
