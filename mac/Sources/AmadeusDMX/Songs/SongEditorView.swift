// The song editor: genre and zoom above, the space for a future lighting editor, the timeline below.
import AmadeusKit
import SwiftUI

struct SongEditorView: View {
    @Environment(AppModel.self) private var model
    @Bindable var editor: SongEditorModel
    let songs: SongsModel

    @State private var confirmLeave = false
    @State private var confirmShare = false
    @State private var renaming = false
    @State private var newName = ""
    @State private var recovery: SongRecovery?

    init(editor: SongEditorModel, songs: SongsModel) {
        self.editor = editor
        self.songs = songs
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            header
            if let preview = editor.preview {
                Text("\(preview.formText)\n\(preview.gridText)").font(.caption).foregroundStyle(.secondary)
            }
            if !editor.message.isEmpty { Text(editor.message).font(.callout).foregroundStyle(.orange) }
            if !editor.genreMessage.isEmpty { Text(editor.genreMessage).font(.caption).foregroundStyle(.secondary) }
            Text("Space reserved for a future lighting editor")
                .font(.callout).foregroundStyle(.tertiary)
                .frame(maxWidth: .infinity, minHeight: 120, maxHeight: .infinity)
                .background(RoundedRectangle(cornerRadius: 8).strokeBorder(.quaternary, style: StrokeStyle(dash: [6])))
            if editor.preview != nil {
                scopeRow
                SongTimelineView(editor: editor, rename: {
                    newName = ""
                    renaming = true
                })
                playControls
            }
        }
        .padding(12)
        .background(shortcuts)
        .task { await editor.load() }
        .onDisappear { editor.pause() }
        .confirmationDialog("Save song changes?", isPresented: $confirmLeave) {
            Button("Save") {
                Task { if await editor.save(model.workspace, songs: songs) { close() } }
            }
            Button("Don't save", role: .destructive) { close() }
            Button("Cancel", role: .cancel) {}
        }
        .confirmationDialog("Use shared sections?", isPresented: $confirmShare) {
            Button("Use shared sections", role: .destructive) {
                Task { await editor.changeScope("shared", model.workspace) }
            }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("This discards this file's own choices. It will use the shared choices, or automatic ones if none exist.")
        }
        .alert("Rename sections", isPresented: $renaming) {
            TextField("Name", text: $newName)
            Button("Rename") { editor.rename(newName) }
            Button("Cancel", role: .cancel) {}
        } message: {
            Text("Leave it empty to use the section type's name.")
        }
        .sheet(isPresented: Binding(get: { recovery != nil }, set: { if !$0 { recovery = nil } })) { recoverySheet }
    }

    private var header: some View {
        HStack(spacing: 12) {
            Button {
                if editor.isDirty { confirmLeave = true } else { close() }
            } label: { Label("Back to songs", systemImage: "chevron.left") }
                .disabled(editor.busy)
            Text(editor.fileName).font(.headline).lineLimit(1).help(editor.path)
            if editor.busy { ProgressView().controlSize(.small) }
            Spacer()
            if let genre = editor.genre {
                Picker("Genre", selection: $editor.genreChoice) {
                    Text(genre.automaticLabel(GenreArt.title)).tag(String?.none)
                    ForEach(genre.genres, id: \.self) { Text(GenreArt.title($0)).tag(String?.some($0)) }
                }
                .frame(width: 280)
                .help(genre.help)
                .disabled(editor.busy)
            }
            Picker("Zoom", selection: $editor.zoom) {
                ForEach(SongEditorModel.zooms, id: \.self) { Text("\(Int($0))×").tag($0) }
            }
            .fixedSize()
            Button("Save") { save() }.disabled(!editor.isDirty || editor.busy)
        }
    }

    private var scopeRow: some View {
        HStack {
            Text(editor.scope == "copy" ? "This file has its own choices, separate from identical copies."
                 : "Section edits are shared with identical copies.")
                .font(.caption).foregroundStyle(.secondary)
            Spacer()
            Button("Recover copy edits…") {
                Task {
                    if let found = await editor.recoveries(), !found.candidates.isEmpty { recovery = found }
                }
            }
            .disabled(!editor.editable || editor.scope == "copy" || editor.sharingBlocked != nil)
            Button(editor.scope == "copy" ? "Use shared sections…" : "Make this copy independent") {
                if editor.scope == "copy" { confirmShare = true }
                else { Task { await editor.changeScope("copy", model.workspace) } }
            }
            .disabled(!editor.editable || editor.sharingBlocked != nil)
            .help(editor.sharingBlocked ?? "")
        }
    }

    private var playControls: some View {
        HStack {
            Button { editor.restart() } label: { Image(systemName: "backward.end.fill") }.help("Restart (⇧Space)")
            Button { editor.togglePlay() } label: { Image(systemName: editor.playing ? "pause.fill" : "play.fill") }
                .help("Play or pause (Space)")
            Text("\(SongTimelineView.clock(editor.position)) / \(SongTimelineView.clock(editor.duration))").monospacedDigit()
            Toggle("Follow playhead", isOn: $editor.follow)
            Spacer()
            Text(editor.selection.count > 1
                 ? "\(editor.selection.count) sections selected. Changes \(editor.scope == "copy" ? "apply to this copy" : "are shared by identical copies")."
                 : "Right-click a section to change it. Drag its edge to move a boundary.")
                .font(.caption).foregroundStyle(.secondary)
        }
    }

    private var recoverySheet: some View {
        VStack(alignment: .leading, spacing: 10) {
            Text("Recover copy edits").font(.headline)
            ForEach(recovery?.candidates ?? [], id: \.location) { candidate in
                Button {
                    recovery = nil
                    Task { await editor.recover(candidate, model.workspace) }
                } label: {
                    Text(candidate.location).lineLimit(2).frame(maxWidth: .infinity, alignment: .leading)
                }
            }
            if let count = recovery?.unreadable, count > 0 {
                Text("\(count) saved edit records could not be read.").font(.caption).foregroundStyle(.orange)
            }
            HStack {
                Spacer()
                Button("Cancel") { recovery = nil }.keyboardShortcut(.cancelAction)
            }
        }
        .padding(20)
        .frame(width: 520)
    }

    /// Keys without a visible button.
    private var shortcuts: some View {
        Group {
            Button("Undo") { editor.undo() }.keyboardShortcut("z", modifiers: .command)
            Button("Redo") { editor.redo() }.keyboardShortcut("z", modifiers: [.command, .shift])
            Button("Save") { save() }.keyboardShortcut("s", modifiers: .command)
            Button("Split") { editor.splitAtPlayhead() }.keyboardShortcut("s", modifiers: [])
            Button("Play") { editor.togglePlay() }.keyboardShortcut(.space, modifiers: [])
            Button("Restart") { editor.restart() }.keyboardShortcut(.space, modifiers: .shift)
        }
        .opacity(0)
        .accessibilityHidden(true)
    }

    private func save() {
        Task { await editor.save(model.workspace, songs: songs) }
    }

    private func close() {
        editor.pause()
        songs.editor = nil
    }
}
