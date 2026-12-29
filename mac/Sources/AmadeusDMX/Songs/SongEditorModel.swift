// One open song: its preview, the section edits not yet saved, the genre choice and playback.
import AVFoundation
import AmadeusKit
import Foundation
import Observation

@MainActor
@Observable
final class SongEditorModel {
    static let zooms: [Double] = [1, 2, 4, 8]
    static let sectionTypes = ["intro", "verse", "verse2", "prechorus", "chorus", "bridge", "middle", "instrumental",
                               "instrumental2", "drop", "outro", "groove", "buildup", "breakdown"]

    static func sectionName(_ type: String) -> String {
        switch type {
        case "": "Phrase"
        case "verse2": "Verse 2"
        case "prechorus": "Pre-chorus"
        case "buildup": "Build-up"
        case "instrumental2": "Instrumental 2"
        default: type.prefix(1).uppercased() + type.dropFirst()
        }
    }

    let path: String
    private let root: URL
    private let command: EngineCommand

    private(set) var preview: SongPreview?
    private(set) var genre: SongGenre?
    var genreChoice: String?
    private(set) var genreMessage = ""
    private(set) var form = SongFormEditor.State()
    private var savedForm = SongFormEditor.State()
    private var undone: [SongFormEditor.State] = []
    private var redone: [SongFormEditor.State] = []
    var selection: Set<Int> = []
    private var anchor = 0

    /// Loading, saving or analysing: no edits meanwhile.
    private(set) var busy = false
    var message = ""

    var zoom = 1.0
    var follow = true
    private(set) var position = 0.0
    private(set) var playing = false
    private(set) var atEnd = false
    /// Goes up on a seek: the timeline brings the playhead into sight.
    private(set) var seeks = 0
    @ObservationIgnored private var player: AVAudioPlayer?
    @ObservationIgnored private var ticker: Task<Void, Never>?

    init(path: String, workspace: Workspace) {
        self.path = path
        root = workspace.root
        command = EngineCommand(workspace)
    }

    var fileName: String { (path as NSString).lastPathComponent }
    var duration: Double { preview?.duration ?? 0 }

    var rows: [SongRow] {
        guard let preview else { return [] }
        if form == savedForm { return preview.sections }
        return SongFormEditor.rows(preview.automatic, form, duration: preview.snapshot?.duration ?? preview.duration)
    }

    var sectionsDirty: Bool { form != savedForm }
    var genreDirty: Bool { genre.map { $0.choice != genreChoice } ?? false }
    var isDirty: Bool { sectionsDirty || genreDirty }
    var editable: Bool { !busy && preview?.snapshot != nil && preview?.automatic.isEmpty == false }
    var canUndo: Bool { editable && !undone.isEmpty }
    var canRedo: Bool { editable && !redone.isEmpty }
    var scope: String { preview?.snapshot?.saved?.scope ?? "shared" }

    private func workspaceMatches(_ workspace: Workspace?) -> Bool {
        if workspace?.root == root { return true }
        message = "The workspace changed. Return to songs and open this track again."
        return false
    }

    // MARK: loading

    func load() async {
        guard preview == nil, !busy else { return }
        busy = true
        message = "Reading the song…"
        do {
            try await readPreview()
            message = ""
        } catch {
            message = "Could not open the song: \(error.localizedDescription)"
        }
        busy = false
        await readGenre()
    }

    private func readPreview() async throws {
        let next = try await SongPreview.read(command, path: path)
        preview = next
        savedForm = SongFormEditor.State(next.snapshot?.saved)
        form = savedForm
        selection = []
        openPlayer()
    }

    private func readGenre() async {
        genreMessage = ""
        do {
            let next = try await SongGenre.read(command, path: path)
            genre = next
            genreChoice = next.choice
        } catch {
            genre = nil
            genreMessage = "Genre unavailable: \(error.localizedDescription)"
        }
    }

    // MARK: editing

    private func apply(_ change: () throws -> SongFormEditor.State) {
        guard editable else { return }
        do {
            let next = try change()
            guard next != form else { return }
            let selected = selection.compactMap { rows.indices.contains($0) ? rows[$0] : nil }
            undone.append(form)
            redone = []
            form = next
            reselect(selected)
            message = ""
        } catch {
            message = error.localizedDescription
        }
    }

    private func reselect(_ old: [SongRow]) {
        guard let start = old.map(\.start).min(), let end = old.map(\.end).max() else {
            selection = []
            return
        }
        selection = Set(rows.indices.filter { (rows[$0].start + rows[$0].end) / 2 >= start && (rows[$0].start + rows[$0].end) / 2 <= end })
    }

    func undo() {
        guard canUndo, let previous = undone.popLast() else { return }
        redone.append(form)
        form = previous
        selection = []
    }

    func redo() {
        guard canRedo, let next = redone.popLast() else { return }
        undone.append(form)
        form = next
        selection = []
    }

    func select(_ index: Int, extend: Bool, toggle: Bool) {
        if extend && !selection.isEmpty {
            selection = Set(min(anchor, index)...max(anchor, index))
        } else if toggle {
            selection.formSymmetricDifference([index])
            anchor = index
        } else {
            selection = [index]
            anchor = index
        }
    }

    func row(at time: Double) -> Int? {
        rows.firstIndex { time >= $0.start && time < $0.end }
    }

    private var selected: [SongRow] {
        let rows = rows
        return selection.sorted().compactMap { rows.indices.contains($0) ? rows[$0] : nil }
    }

    private var editDuration: Double { preview?.snapshot?.duration ?? duration }

    func setType(_ type: String) {
        let selected = selected
        apply { SongFormEditor.label(form, duration: editDuration, selected: selected, names: selected.map { _ in type }) }
    }

    func resetToAnalysis() {
        let selected = selected
        apply { SongFormEditor.label(form, duration: editDuration, selected: selected, names: selected.map { _ in nil }) }
    }

    func rename(_ text: String) {
        let selected = selected
        let text = String(text.trimmingCharacters(in: .whitespacesAndNewlines).prefix(200))
        apply { SongFormEditor.rename(form, selected: selected, to: text.isEmpty ? nil : text) }
    }

    func split(at time: Double?) {
        guard let row = selected.first, selection.count == 1 else {
            message = "Select one section to split."
            return
        }
        apply { try SongFormEditor.split(form, row: row, at: time, beats: preview?.beats ?? []) }
    }

    func splitAtPlayhead() {
        guard let i = rows.firstIndex(where: { position > $0.start && position < $0.end }) else {
            message = "Move the playhead inside a section to split it."
            return
        }
        selection = [i]
        anchor = i
        split(at: position)
    }

    func merge() {
        let selected = selected
        apply { try SongFormEditor.merge(form, selected: selected) }
    }

    func move(boundary left: Int, to time: Double) {
        apply { try SongFormEditor.move(form, rows: rows, left: left, to: time) }
    }

    func autoAnalyse(_ workspace: Workspace?) async {
        let selected = selected
        guard editable, workspaceMatches(workspace), !selected.isEmpty,
              let preview, let snapshot = preview.snapshot else { return }
        busy = true
        message = "Analysing the selected sections…"
        do {
            let names = try await SongEdit.reanalyse(command, path: path, snapshot: snapshot, selected: selected,
                                                     expected: preview.sections, sections: form.edits, labels: form.labels)
            busy = false
            apply { SongFormEditor.label(form, duration: editDuration, selected: selected, names: names) }
            message = ""
        } catch {
            busy = false
            message = "Auto analysis failed: \(error.localizedDescription)"
        }
    }

    // MARK: saving

    /// True when nothing is left unsaved.
    @discardableResult
    func save(_ workspace: Workspace?, songs: SongsModel) async -> Bool {
        guard !busy, workspaceMatches(workspace) else { return false }
        guard isDirty else { return true }
        busy = true
        defer { busy = false }
        message = "Saving…"
        var sectionsSaved = false
        do {
            if sectionsDirty, let preview, let snapshot = preview.snapshot {
                let result = try await SongEdit.replace(command, path: path, snapshot: snapshot, expected: preview.sections,
                                                        sections: form.edits, labels: form.labels)
                let shown = result.sections ?? rows   // read before the preview is written to
                self.preview?.sections = shown
                self.preview?.snapshot?.saved = result.saved
                savedForm = form
                sectionsSaved = true
            }
            if genreDirty, let genre {
                let saved = try await SongGenre.change(command, path: path, to: genreChoice, expected: genre)
                self.genre = saved
                genreChoice = saved.choice
                songs.genreSaved(path, saved)
            }
        } catch {
            message = sectionsSaved ? "Sections were saved, but the genre could not be saved: \(error.localizedDescription)"
                : "Save failed: \(error.localizedDescription)"
            return false
        }
        // read it again: the next change must be checked against what is on disk now
        let history = (undone, redone)
        do {
            try await readPreview()
            (undone, redone) = history
            message = "Saved."
        } catch {
            preview?.snapshot = nil
            message = "Saved, but the song could not be read again: \(error.localizedDescription). Reopen it."
        }
        return true
    }

    // MARK: sharing with identical copies

    var sharingBlocked: String? {
        if genreDirty { return "Save the genre first." }
        if scope == "copy" && sectionsDirty { return "Save the sections first." }
        return nil
    }

    func changeScope(_ scope: String, _ workspace: Workspace?) async {
        guard editable, sharingBlocked == nil, workspaceMatches(workspace),
              let preview, let snapshot = preview.snapshot else { return }
        await changeSharing { try await SongEdit.scope(self.command, path: self.path, snapshot: snapshot,
                                                       expected: preview.sections, scope: scope) }
    }

    func recoveries() async -> SongRecovery? {
        guard editable, let snapshot = preview?.snapshot else { return nil }
        busy = true
        defer { busy = false }
        do {
            let found = try await SongEdit.recoveries(command, path: path, snapshot: snapshot)
            var notes: [String] = []
            if found.candidates.isEmpty { notes.append("No copy edits were found to recover.") }
            if found.unreadable > 0 { notes.append("\(found.unreadable) saved edit records could not be read.") }
            message = notes.joined(separator: " ")
            return found
        } catch {
            message = "Could not look for copy edits: \(error.localizedDescription)"
            return nil
        }
    }

    func recover(_ candidate: SongRecovery.Candidate, _ workspace: Workspace?) async {
        guard editable, sharingBlocked == nil, workspaceMatches(workspace),
              let preview, let snapshot = preview.snapshot else { return }
        await changeSharing { try await SongEdit.recover(self.command, path: self.path, snapshot: snapshot,
                                                         expected: preview.sections, candidate: candidate) }
    }

    private func changeSharing(_ change: () async throws -> SongEditResult) async {
        busy = true
        defer { busy = false }
        let at = position
        closePlayer()   // the change may rewrite the file's ID
        do {
            _ = try await change()
        } catch {
            openPlayer()
            seek(at)
            message = "The change failed: \(error.localizedDescription)"
            return
        }
        do {
            undone = []
            redone = []
            try await readPreview()
            seek(at)
            await readGenre()
            message = ""
        } catch {
            preview?.snapshot = nil
            message = "Section sharing could not be confirmed. Reopen the song to check it."
        }
    }

    // MARK: playback

    private func openPlayer() {
        guard player == nil, let source = preview?.source else { return }
        player = try? AVAudioPlayer(contentsOf: URL(fileURLWithPath: source))
        player?.prepareToPlay()
    }

    private func closePlayer() {
        pause()
        player = nil
    }

    func togglePlay() { playing ? pause() : play() }

    func play() {
        guard let player else {
            message = "This file can't be played here."
            return
        }
        atEnd = false
        player.currentTime = position
        guard player.play() else { return }
        playing = true
        ticker?.cancel()
        ticker = Task { [weak self] in
            while !Task.isCancelled {
                try? await Task.sleep(for: .milliseconds(33))
                guard let self, !Task.isCancelled, let player = self.player else { return }
                if player.isPlaying {
                    self.position = player.currentTime
                } else {
                    self.playing = false
                    self.position = 0
                    self.atEnd = true
                    return
                }
            }
        }
    }

    func pause() {
        ticker?.cancel()
        player?.pause()
        playing = false
    }

    func restart() {
        seek(0)
        play()
    }

    func seek(_ time: Double) {
        atEnd = false
        position = min(max(0, time), duration)
        player?.currentTime = position
        seeks += 1
    }
}
