// The Songs page: favourite folders, the computer's files and VirtualDJ's lists on the left, their songs on the
// right. A double click opens a song on the timeline.
import AmadeusKit
import SwiftUI

struct SongsView: View {
    @Environment(AppModel.self) private var model

    var body: some View {
        let songs = model.songs
        Group {
            if let editor = songs.editor {
                SongEditorView(editor: editor, songs: songs)
            } else {
                SongBrowserView(songs: songs)
            }
        }
        .onAppear { songs.appear(model) }
    }
}

private struct SongBrowserView: View {
    @Bindable var songs: SongsModel
    @State private var showErrors = false

    var body: some View {
        HSplitView {
            tree.frame(minWidth: 200, idealWidth: 260, maxWidth: 420)
            list.frame(minWidth: 420, maxWidth: .infinity)
        }
        .alert("Preparation storage", isPresented: Binding(
            get: { songs.confirmation != nil }, set: { if !$0 { songs.confirmation = nil } }
        ), presenting: songs.confirmation) { confirmation in
            Button("Start preparation") { confirmation.start() }
            Button("Cancel", role: .cancel) {}
        } message: { Text($0.message) }
        .sheet(isPresented: $showErrors) {
            VStack(alignment: .leading, spacing: 12) {
                Text("Preparation errors").font(.headline)
                ScrollView {
                    Text(songs.errors.joined(separator: "\n\n"))
                        .textSelection(.enabled)
                        .frame(maxWidth: .infinity, alignment: .leading)
                }
                HStack {
                    Spacer()
                    Button("Close") { showErrors = false }.keyboardShortcut(.cancelAction)
                }
            }
            .padding(20)
            .frame(width: 560, height: 360)
        }
    }

    private var tree: some View {
        List(selection: Binding(get: { songs.treeSelection }, set: { id in
            songs.treeSelection = id
            if let id { songs.show(id.source) }
        })) {
            SwiftUI.Section("Favourites") {
                if songs.favorites.isEmpty {
                    Text("Right-click a folder to add it here.").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(songs.favorites, id: \.self) { path in
                    let url = URL(fileURLWithPath: path, isDirectory: true)
                    SongTreeRow(songs: songs, id: SongTreeID(favorite: true, source: .folder(url)), symbol: "star.fill")
                }
                if !songs.favoriteMessage.isEmpty {
                    Text(songs.favoriteMessage).font(.caption).foregroundStyle(.red)
                }
            }
            SwiftUI.Section("Computer") {
                ForEach(songs.roots, id: \.self) { source in
                    SongTreeRow(songs: songs, id: SongTreeID(source: source), name: songs.rootNames[source])
                }
            }
            SwiftUI.Section("VirtualDJ") {
                if songs.djRoots.isEmpty {
                    Text("No VirtualDJ library was found.").font(.caption).foregroundStyle(.secondary)
                }
                ForEach(songs.djRoots, id: \.self) { source in
                    SongTreeRow(songs: songs, id: SongTreeID(source: source))
                }
            }
            if !songs.treeMessage.isEmpty {
                Text(songs.treeMessage).font(.caption).foregroundStyle(.red)
            }
        }
    }

    private var list: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack {
                Text(songs.heading).font(.headline).lineLimit(1)
                Spacer()
                if case .folder(let url)? = songs.treeSelection?.source {
                    Button { songs.toggleFavorite(url) } label: {
                        Image(systemName: songs.isFavorite(url) ? "star.fill" : "star")
                    }
                    .help(songs.isFavorite(url) ? "Remove from favourites" : "Add to favourites")
                }
                Button { songs.reload() } label: { Image(systemName: "arrow.clockwise") }.help("Refresh")
                prepareMenu
                if songs.queue.isRunning || songs.checkingStorage {
                    Button("Stop") { songs.stopPreparation() }
                }
                if songs.queue.canRetry {
                    Button("Retry unfinished") { songs.retryUnfinished() }
                }
            }
            Text(songs.listMessage).font(.callout).foregroundStyle(.secondary)
            List(songs.pageEntries, selection: $songs.selection) { entry in
                SongListRow(songs: songs, entry: entry)
            }
            .contextMenu(forSelectionType: Int.self) { ids in
                if !ids.isEmpty {
                    Button("Open song preview") { open(ids) }.disabled(ids.count != 1)
                    Divider()
                    Button("Analyse audio and separate instruments") { songs.prepareSelected(ids, kinds: [.audio, .instruments]) }
                    Button("Analyse selected audio") { songs.prepareSelected(ids, kinds: [.audio]) }
                    Button("Separate selected instruments") { songs.prepareSelected(ids, kinds: [.instruments]) }
                }
            } primaryAction: { ids in
                open(ids)
            }
            if songs.pageCount > 1 {
                HStack {
                    Button("Previous") { songs.turnPage(-1) }.disabled(songs.page == 0)
                    Button("Next") { songs.turnPage(1) }.disabled(songs.page + 1 >= songs.pageCount)
                    Text("(showing \(songs.page * SongsModel.pageSize + 1)–\(songs.page * SongsModel.pageSize + songs.pageEntries.count)) Selection applies to this page.")
                        .font(.caption).foregroundStyle(.secondary)
                }
            }
            if let notice = songs.notice { Text(notice).font(.caption).foregroundStyle(.orange) }
            if !songs.genreMessage.isEmpty { Text(songs.genreMessage).font(.caption).foregroundStyle(.secondary) }
            if songs.queue.isRunning {
                ProgressView(value: Double(songs.queue.completed + songs.queue.failed),
                             total: Double(max(1, songs.queue.jobs.count)))
            }
            Text(songs.checkingStorage ? "Checking the storage…" : songs.queue.statusText)
                .font(.caption).foregroundStyle(.secondary)
        }
        .padding(10)
    }

    private var prepareMenu: some View {
        Menu("Prepare") {
            Button("Analyse audio and separate instruments") { songs.prepareSelected(songs.selection, kinds: [.audio, .instruments]) }
                .disabled(songs.selection.isEmpty)
            Button("Analyse selected audio") { songs.prepareSelected(songs.selection, kinds: [.audio]) }
                .disabled(songs.selection.isEmpty)
            Button("Separate selected instruments") { songs.prepareSelected(songs.selection, kinds: [.instruments]) }
                .disabled(songs.selection.isEmpty)
            Divider()
            Button("View preparation errors…") { showErrors = true }.disabled(songs.errors.isEmpty)
            Button("Download instrument model…") { songs.downloadModel() }.disabled(songs.queue.isRunning)
        }
        .fixedSize()
        .disabled(songs.checkingStorage)
    }

    private func open(_ ids: Set<Int>) {
        guard ids.count == 1, let entry = songs.entries.first(where: { ids.contains($0.id) }) else { return }
        if let reason = entry.reason {
            songs.notice = reason
        } else if let workspace = songs.app?.workspace {
            songs.editor = SongEditorModel(path: entry.path, workspace: workspace)
        }
    }
}

private struct SongTreeRow: View {
    let songs: SongsModel
    let id: SongTreeID
    var name: String?
    var symbol: String?

    var body: some View {
        if id.source.expands {
            DisclosureGroup(isExpanded: Binding(get: { songs.expanded.contains(id) }, set: { songs.setExpanded(id, $0) })) {
                ForEach(songs.children[id.source] ?? [], id: \.self) { child in
                    SongTreeRow(songs: songs, id: SongTreeID(favorite: id.favorite, source: child))
                }
            } label: { label }
            .tag(id)
        } else {
            label.tag(id)
        }
    }

    private var label: some View {
        Label(name ?? id.source.name, systemImage: symbol ?? icon)
            .lineLimit(1)
            .contextMenu {
                if case .folder(let url) = id.source {
                    Button(songs.isFavorite(url) ? "Remove from favourites" : "Add to favourites") { songs.toggleFavorite(url) }
                    Button("Prepare songs in this folder (no subfolders)") { songs.prepareAll(in: id.source) }
                        .disabled(songs.queue.isRunning)
                } else if !id.source.expands {
                    Button("Prepare songs in this VirtualDJ list") { songs.prepareAll(in: id.source) }
                        .disabled(songs.queue.isRunning)
                }
            }
    }

    private var icon: String {
        switch id.source {
        case .folder: "folder"
        case .list(let node):
            switch node.kind {
            case .folder: "folder"
            case .database: "cylinder.split.1x2"
            case .virtualFolder: "music.note.list"
            case .playlist: "list.bullet"
            }
        }
    }
}

private struct SongListRow: View {
    let songs: SongsModel
    let entry: SongEntry

    var body: some View {
        HStack(spacing: 10) {
            VStack(alignment: .leading, spacing: 1) {
                Text(entry.artist.isEmpty ? entry.name : "\(entry.artist) - \(entry.name)").lineLimit(1)
                if let reason = entry.reason { Text(reason).font(.caption).foregroundStyle(.orange) }
                if let job = songs.queue.running, job.path == entry.path {
                    Text(job.stageText).font(.caption).foregroundStyle(.secondary)
                }
            }
            Spacer(minLength: 8)
            if entry.reason == nil {
                genreMenu
                statusIcon(.audio, "waveform")
                statusIcon(.instruments, "square.stack.3d.up")
            }
        }
        .help(entry.path)
    }

    @ViewBuilder private var genreMenu: some View {
        if let genre = songs.genres[entry.path] {
            Picker("Genre", selection: Binding(get: { genre.choice }, set: { songs.setGenre($0, for: entry.path) })) {
                Text(genre.automaticLabel(GenreArt.title)).tag(String?.none)
                ForEach(genre.genres, id: \.self) { Text(GenreArt.title($0)).tag(String?.some($0)) }
            }
            .labelsHidden()
            .frame(width: 210)
            .help(genre.help)
        } else {
            Text(songs.genreErrors[entry.path] == nil ? "" : "Genre unavailable")
                .font(.caption).foregroundStyle(.secondary)
                .frame(width: 210)
                .help(songs.genreErrors[entry.path] ?? "")
        }
    }

    private func statusIcon(_ kind: SongJobKind, _ symbol: String) -> some View {
        let status = songs.statuses[entry.path]
        let cached = kind == .audio ? status?.analysis : status?.stems
        var job = songs.queue.jobs.first { $0.path == entry.path && $0.kind == kind }?.state
        if job == .complete && !songs.queue.isRunning { job = nil }
        let color: Color = switch job {
        case .queued?, .running?: .orange
        case .failed?: .red
        case .complete?: .green
        default:
            switch cached {
            case "cached": .green
            case "error", "unreadable": .red
            case "incomplete", "stale": .orange
            default: .secondary
            }
        }
        return Image(systemName: symbol)
            .foregroundStyle(color)
            .help(SongStatus.label(kind, cached, job))
    }
}
