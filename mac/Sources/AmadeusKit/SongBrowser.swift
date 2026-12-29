// The Songs page's file tree: folders, the audio files in them, favourite folders and the timeline's follow.
import Foundation

public enum SongFiles {
    public static let audioExtensions: Set<String> = ["mp3", "wav", "flac", "aiff", "aif", "m4a", "aac", "ogg", "opus", "alac"]

    public static func isAudio(_ path: String) -> Bool {
        audioExtensions.contains((path as NSString).pathExtension.lowercased())
    }

    /// The folders and audio files in a folder, hidden ones left out, sorted by name.
    public static func list(_ folder: URL) throws -> (folders: [URL], songs: [URL]) {
        let items = try FileManager.default.contentsOfDirectory(
            at: folder, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])
        var folders: [URL] = [], songs: [URL] = []
        for item in items {
            let directory = (try? item.resolvingSymlinksInPath().resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true
            if directory { folders.append(item) } else if isAudio(item.path) { songs.append(item) }
        }
        return (folders.sorted(by: byName), songs.sorted(by: byName))
    }

    static func byName(_ a: URL, _ b: URL) -> Bool {
        let x = a.lastPathComponent, y = b.lastPathComponent
        let order = x.caseInsensitiveCompare(y)
        return order == .orderedSame ? x < y : order == .orderedAscending
    }

    /// Where the tree starts: your home folder, Music and every drive.
    public static func roots() -> [(name: String, url: URL)] {
        let home = FileManager.default.homeDirectoryForCurrentUser
        var roots = [(name: "Home", url: home),
                     (name: "Music", url: home.appendingPathComponent("Music", isDirectory: true))]
        let volumes = URL(fileURLWithPath: "/Volumes", isDirectory: true)
        for volume in (try? list(volumes).folders) ?? [] {
            roots.append((name: volume.lastPathComponent, url: volume))
        }
        return roots
    }
}

/// Folders pinned above the tree, saved with your data.
public struct SongFolderFavorites: Sendable {
    public let file: URL
    public private(set) var folders: [String] = []

    public init(data: URL) { file = data.appendingPathComponent("song-folder-favorites.json") }

    static func normalize(_ path: String) -> String {
        var path = path
        while path.count > 1, path.hasSuffix("/") { path.removeLast() }
        return path
    }

    public mutating func load() throws {
        guard FileManager.default.fileExists(atPath: file.path) else { folders = []; return }
        let saved = try JSONDecoder().decode([String].self, from: Data(contentsOf: file))
        var seen = Set<String>()
        folders = saved.map(Self.normalize).filter { $0.hasPrefix("/") && seen.insert($0).inserted }
    }

    public func contains(_ path: String) -> Bool { folders.contains(Self.normalize(path)) }

    public mutating func toggle(_ path: String) throws {
        let path = Self.normalize(path)
        var next = folders
        if let i = next.firstIndex(of: path) { next.remove(at: i) } else { next.append(path) }
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        try JSONEncoder().encode(next).write(to: file, options: .atomic)
        folders = next
    }
}

/// Where the timeline scrolls to keep the playhead in sight.
public enum TimelineFollow {
    public static func offset(position: Double, content: Double, viewport: Double, current: Double,
                              enabled: Bool, atEnd: Bool, moving: Bool) -> Double {
        guard enabled, !atEnd, moving else { return current }
        return min(max(0, position * content - viewport * 0.2), max(0, content - viewport))
    }
}
