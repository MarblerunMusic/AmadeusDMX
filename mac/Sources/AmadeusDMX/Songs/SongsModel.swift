// The Songs page's state: the trees, the selected list, what is cached, genres and offline preparation.
// AppModel keeps it, so an open song and a running preparation survive a change of page.
import AmadeusKit
import Foundation
import Observation

enum SongSource: Hashable {
    case folder(URL)
    case list(VirtualDJNode)

    var name: String {
        switch self {
        case .folder(let url): url.lastPathComponent
        case .list(let node): node.name
        }
    }

    var expands: Bool {
        switch self {
        case .folder: true
        case .list(let node): node.kind == .folder
        }
    }
}

struct SongTreeID: Hashable {
    var favorite = false
    var source: SongSource
}

struct SongEntry: Identifiable, Hashable {
    var id: Int
    var path: String
    var name: String
    var artist = ""
    var reason: String?
}

struct PreparationConfirmation: Identifiable {
    let id = UUID()
    var message: String
    var start: @MainActor () -> Void
}

@MainActor
@Observable
final class SongsModel {
    static let pageSize = 250

    let queue = SongPreparationQueue()
    var editor: SongEditorModel?

    var roots: [SongSource] = []
    var rootNames: [SongSource: String] = [:]
    var djRoots: [SongSource] = []
    var expanded: Set<SongTreeID> = []
    var children: [SongSource: [SongSource]] = [:]
    var treeSelection: SongTreeID?
    var treeMessage = ""

    var favorites: [String] = []
    var favoriteMessage = ""
    @ObservationIgnored private var favoriteStore: SongFolderFavorites?

    var heading = ""
    var listMessage = "Select a folder to see its songs."
    var entries: [SongEntry] = []
    var selection: Set<Int> = []
    var page = 0
    var paged = false

    var statuses: [String: SongStatus] = [:]
    var genres: [String: SongGenre] = [:]
    var genreErrors: [String: String] = [:]
    var genreMessage = ""
    var notice: String?
    var confirmation: PreparationConfirmation?
    var checkingStorage = false

    @ObservationIgnored weak var app: AppModel?
    @ObservationIgnored private var listTask: Task<Void, Never>?
    @ObservationIgnored private var statusTask: Task<Void, Never>?
    @ObservationIgnored private var genreTask: Task<Void, Never>?
    @ObservationIgnored private var storageTask: Task<Void, Never>?

    init() {
        queue.onFinished = { [weak self] in
            self?.readStatuses()
            self?.readGenres()
        }
    }

    var command: EngineCommand? { app?.workspace.map(EngineCommand.init) }

    /// Preparation and genre estimates take the processor: not while a show runs.
    var showRunning: Bool { app.map { $0.engineRunning || $0.feed.state == .connected } ?? false }

    var pageEntries: [SongEntry] {
        guard paged else { return entries }
        return Array(entries.dropFirst(page * Self.pageSize).prefix(Self.pageSize))
    }

    var pageCount: Int { paged ? max(1, (entries.count + Self.pageSize - 1) / Self.pageSize) : 1 }

    func appear(_ app: AppModel) {
        self.app = app
        if roots.isEmpty { reload() }
        else {
            readStatuses()
            readGenres()
        }
    }

    // MARK: tree

    func reload() {
        let found = SongFiles.roots()
        roots = found.map { .folder($0.url) }
        rootNames = Dictionary(found.map { (SongSource.folder($0.url), $0.name) }) { a, _ in a }
        djRoots = VirtualDJLibrary.sources().map { .list($0) }
        children = [:]
        treeMessage = ""
        for id in expanded { load(id.source) }
        loadFavorites()
        if let source = treeSelection?.source { show(source) }
    }

    func setExpanded(_ id: SongTreeID, _ open: Bool) {
        if open {
            expanded.insert(id)
            if children[id.source] == nil { load(id.source) }
        } else {
            expanded.remove(id)
        }
    }

    private func load(_ source: SongSource) {
        Task {
            do {
                children[source] = try await Task.detached { () throws -> [SongSource] in
                    switch source {
                    case .folder(let url): return try SongFiles.list(url).folders.map { .folder($0) }
                    case .list(let node): return try VirtualDJLibrary.children(node).map { .list($0) }
                    }
                }.value
            } catch {
                children[source] = []
                treeMessage = "Could not open \(source.name): \(error.localizedDescription)"
            }
        }
    }

    private func loadFavorites() {
        guard let data = app?.workspace?.data else { return }
        var store = SongFolderFavorites(data: data)
        do {
            try store.load()
            favoriteStore = store
            favorites = store.folders
            favoriteMessage = ""
        } catch {
            favoriteStore = nil
            favorites = []
            favoriteMessage = "Could not read the favourite folders: \(error.localizedDescription)"
        }
    }

    func isFavorite(_ url: URL) -> Bool { favoriteStore?.contains(url.path) == true }

    func toggleFavorite(_ url: URL) {
        guard var store = favoriteStore else { return }
        do {
            try store.toggle(url.path)
            favoriteStore = store
            favorites = store.folders
            favoriteMessage = ""
        } catch {
            favoriteMessage = "Could not save the favourite folders: \(error.localizedDescription)"
        }
    }

    // MARK: songs

    func show(_ source: SongSource) {
        listTask?.cancel()
        statusTask?.cancel()
        genreTask?.cancel()
        heading = source.name
        listMessage = "Loading…"
        entries = []
        selection = []
        page = 0
        notice = nil
        listTask = Task {
            do {
                let found = try await Task.detached { try Self.songs(source) }.value
                guard !Task.isCancelled else { return }
                entries = found.entries
                paged = found.paged
                listMessage = found.message
                readStatuses()
                readGenres()
            } catch {
                guard !Task.isCancelled else { return }
                listMessage = "Could not open \(source.name): \(error.localizedDescription)"
            }
        }
    }

    nonisolated private static func songs(_ source: SongSource) throws -> (entries: [SongEntry], paged: Bool, message: String) {
        let entries: [SongEntry]
        let paged: Bool
        switch source {
        case .folder(let url):
            entries = try SongFiles.list(url).songs.enumerated().map {
                SongEntry(id: $0.offset, path: $0.element.path, name: $0.element.lastPathComponent)
            }
            paged = false
        case .list(let node):
            let list = try VirtualDJLibrary.tracks(node)
            if list.isFilter { return ([], false, VirtualDJLibrary.filterMessage) }
            entries = list.tracks.enumerated().map {
                SongEntry(id: $0.offset, path: $0.element.path, name: $0.element.name,
                          artist: $0.element.artist, reason: $0.element.reason)
            }
            paged = true
        }
        var message = entries.count == 1 ? "1 song" : "\(entries.count) songs"
        let unavailable = entries.filter { $0.reason != nil }.count
        if unavailable > 0 { message += ". \(unavailable) unavailable or unsupported; each one says why." }
        return (entries, paged, message)
    }

    func turnPage(_ by: Int) {
        page = min(max(0, page + by), pageCount - 1)
        selection = []
        readStatuses()
        readGenres()
    }

    private var readyPaths: [String] {
        var seen = Set<String>()
        return pageEntries.filter { $0.reason == nil }.map(\.path).filter { seen.insert($0).inserted }
    }

    func readStatuses() {
        statusTask?.cancel()
        let paths = readyPaths
        guard let command, !paths.isEmpty else { return }
        statusTask = Task {
            do {
                let found = try await SongStatus.read(command, paths: paths)
                guard !Task.isCancelled else { return }
                for status in found { statuses[status.path] = status }
            } catch {
                if !Task.isCancelled { notice = "Could not check what is cached: \(error.localizedDescription)" }
            }
        }
    }

    // MARK: genres

    func readGenres() {
        genreTask?.cancel()
        let paths = readyPaths
        genreMessage = ""
        guard let command, !paths.isEmpty else { return }
        if showRunning || queue.isRunning {
            genreMessage = "Genre loading pauses while a show runs or songs are prepared."
            return
        }
        genreTask = Task {
            do {
                try await SongGenre.readBatch(command, paths: paths) { [weak self] result in
                    DispatchQueue.main.async {
                        MainActor.assumeIsolated {
                            self?.genres[result.path] = result.snapshot
                            self?.genreErrors[result.path] = result.error
                        }
                    }
                }
            } catch {
                if !Task.isCancelled { genreMessage = error.localizedDescription }
            }
        }
    }

    func setGenre(_ choice: String?, for path: String) {
        guard let command, let current = genres[path], current.choice != choice else { return }
        genres[path] = nil
        Task {
            do {
                let saved = try await SongGenre.change(command, path: path, to: choice, expected: current)
                genreSaved(path, saved)
                genreMessage = "Genre saved. The new genre applies when the show is restarted."
            } catch {
                genres[path] = current
                genreMessage = "The genre could not be saved: \(error.localizedDescription)"
            }
        }
    }

    /// Identical copies share their choice.
    func genreSaved(_ path: String, _ saved: SongGenre) {
        genres[path] = saved
        for (other, genre) in genres where other != path && genre.identity == saved.identity {
            genres[other]?.choice = saved.choice
            genres[other]?.source = saved.source
        }
    }

    // MARK: preparation

    func prepare(_ paths: [String], kinds: [SongJobKind]) {
        guard !queue.isRunning, !checkingStorage else { return }
        var seen = Set<String>()
        let unique = paths.filter { seen.insert($0).inserted }
        guard !unique.isEmpty else { return }
        confirmStorage(unique, instruments: kinds.contains(.instruments)) { [weak self] command in
            self?.queue.start(unique, kinds: kinds, runner: SongPreparationQueue.runner(command))
        }
    }

    func prepareSelected(_ ids: Set<Int>, kinds: [SongJobKind]) {
        prepare(entries.filter { ids.contains($0.id) && $0.reason == nil }.map(\.path), kinds: kinds)
    }

    /// Every song of a folder (no subfolders) or of a VirtualDJ list.
    func prepareAll(in source: SongSource) {
        guard !queue.isRunning else { return }
        Task {
            do {
                let found = try await Task.detached { try Self.songs(source) }.value
                if found.message == VirtualDJLibrary.filterMessage {
                    notice = found.message
                    return
                }
                let ready = found.entries.filter { $0.reason == nil }.map(\.path)
                let skipped = found.entries.count - ready.count
                notice = skipped > 0 ? "\(skipped) unavailable or unsupported songs are skipped."
                    : ready.isEmpty ? "There are no songs to prepare here." : nil
                prepare(ready, kinds: [.audio, .instruments])
            } catch {
                notice = "Could not open \(source.name): \(error.localizedDescription)"
            }
        }
    }

    func retryUnfinished() {
        guard queue.canRetry, !checkingStorage, !refuseDuringShow() else { return }
        let retried = queue.jobs.filter { $0.state == .failed || $0.state == .cancelled }
        if retried.allSatisfy({ $0.kind == .modelDownload }) {
            queue.retryUnfinished()
            return
        }
        var seen = Set<String>()
        let paths = retried.map(\.path).filter { seen.insert($0).inserted }
        let instruments = retried.filter { $0.kind == .instruments }.map(\.path)
        confirmStorage(paths, instruments: !instruments.isEmpty, sizing: instruments) { [weak self] _ in
            self?.queue.retryUnfinished()
        }
    }

    func downloadModel() {
        guard !queue.isRunning, !refuseDuringShow(), let command else { return }
        confirmation = PreparationConfirmation(message: "This downloads the Demucs separation model from the internet for offline use. Install Instrument analysis in Settings first. No songs are uploaded.") { [weak self] in
            guard let self, !self.refuseDuringShow() else { return }
            self.queue.downloadModel(runner: SongPreparationQueue.runner(command))
        }
    }

    private func refuseDuringShow() -> Bool {
        if showRunning { notice = "Stop the show before preparing songs." }
        return showRunning
    }

    /// Ask before preparing, with the room it takes. `sizing`: count only these songs' instruments (a retry).
    private func confirmStorage(_ paths: [String], instruments: Bool, sizing: [String]? = nil,
                                start: @escaping @MainActor (EngineCommand) -> Void) {
        guard !refuseDuringShow(), let command else { return }
        checkingStorage = true
        storageTask = Task {
            defer { checkingStorage = false }
            do {
                var storage = try await SongStorage.read(command, paths: paths)
                if let sizing {
                    let wanted = Set(sizing)
                    storage.files = storage.files.filter { wanted.contains($0.path) }
                }
                try Task.checkCancellation()
                confirmation = PreparationConfirmation(
                    message: storage.message(songs: paths.count, instruments: instruments)
                ) { [weak self] in
                    guard let self, !self.refuseDuringShow() else { return }
                    self.genreTask?.cancel()
                    start(command)
                }
            } catch {
                if !Task.isCancelled { notice = "Could not check the storage: \(error.localizedDescription)" }
            }
        }
    }

    func stopPreparation() {
        storageTask?.cancel()
        confirmation = nil
        queue.stop()
    }

    /// What the sidebar says while you are on another page: preparation and its result, a song loading or saving.
    var activity: String? {
        if queue.isRunning { return queue.statusText }
        if let editor, editor.busy { return "\(editor.fileName): \(editor.message)" }
        if queue.jobs.isEmpty || showRunning { return nil }
        return queue.statusText
    }

    var errors: [String] {
        queue.jobs.compactMap { job in
            job.error.map { "\(job.path.isEmpty ? "Model download" : job.path): \($0)" }
        }
    }

    /// A show is starting, or the app quits: nothing else may keep the processor busy.
    func stopForShow() {
        stopPreparation()
        genreTask?.cancel()
        editor?.pause()
    }
}
