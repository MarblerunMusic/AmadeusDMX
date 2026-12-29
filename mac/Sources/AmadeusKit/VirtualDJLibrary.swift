// VirtualDJ's song lists (database, virtual folders, playlists, My Lists, history), read without changing them.
import Foundation

public struct VirtualDJTrack: Hashable, Sendable {
    public enum State: Sendable { case ready, missing, disconnected, unavailable, unsupported, unresolved }

    public var path: String
    public var name: String
    public var artist: String
    public var state: State

    public var reason: String? {
        switch state {
        case .ready: return nil
        case .missing: return "File not found. Reconnect its drive or locate it in VirtualDJ."
        case .disconnected:
            let drive = path.split(separator: "/").dropFirst().first.map(String.init) ?? "of this song"
            return "Drive \(drive) isn't connected. Connect it, then refresh."
        case .unavailable: return "The file cannot be accessed."
        case .unsupported:
            return path.contains("://") ? "Streaming tracks cannot be prepared without a local audio file."
                : "This file type cannot be prepared."
        case .unresolved: return "The track's path cannot be resolved safely."
        }
    }
}

public struct VirtualDJNode: Hashable, Sendable {
    public enum Kind: Hashable, Sendable { case folder, database, virtualFolder, playlist }

    public var name: String
    public var path: URL
    public var kind: Kind
}

public struct VirtualDJList: Sendable {
    public var tracks: [VirtualDJTrack] = []
    /// A filter folder: a dynamic search VirtualDJ runs, which holds no songs.
    public var isFilter = false
}

public enum VirtualDJLibrary {
    public static let filterMessage = "VirtualDJ filter folders are dynamic searches and aren't supported yet."

    public static func home() -> URL {
        let user = FileManager.default.homeDirectoryForCurrentUser
        let homes = [user.appendingPathComponent("Library/Application Support/VirtualDJ", isDirectory: true),
                     user.appendingPathComponent("Documents/VirtualDJ", isDirectory: true)]
        let fm = FileManager.default
        return homes.first { h in ["settings.xml", "database.xml"].contains { fm.fileExists(atPath: h.appendingPathComponent($0).path) } }
            ?? homes.first { fm.fileExists(atPath: $0.path) }
            ?? homes[0]
    }

    /// The top of the VirtualDJ tree: only what exists.
    public static func sources(home: URL = VirtualDJLibrary.home(), drives: [URL]? = nil) -> [VirtualDJNode] {
        let fm = FileManager.default
        var nodes: [VirtualDJNode] = []
        let database = home.appendingPathComponent("database.xml")
        if fm.fileExists(atPath: database.path) { nodes.append(.init(name: "Main database", path: database, kind: .database)) }
        for (name, folder) in [("Virtual folders", "Folders"), ("Playlists", "Playlists"), ("My Lists", "MyLists"), ("History", "History")] {
            let url = home.appendingPathComponent(folder, isDirectory: true)
            if fm.fileExists(atPath: url.path) { nodes.append(.init(name: name, path: url, kind: .folder)) }
        }
        let volumes = drives ?? (try? SongFiles.list(URL(fileURLWithPath: "/Volumes")).folders) ?? []
        for drive in volumes {
            let url = drive.appendingPathComponent("VirtualDJ/database.xml")
            if fm.fileExists(atPath: url.path) && url.standardizedFileURL != database.standardizedFileURL {
                nodes.append(.init(name: "Drive \(drive.lastPathComponent) database", path: url, kind: .database))
            }
        }
        return nodes
    }

    public static func children(_ node: VirtualDJNode) throws -> [VirtualDJNode] {
        guard node.kind == .folder else { return [] }
        let items = try FileManager.default.contentsOfDirectory(
            at: node.path, includingPropertiesForKeys: [.isDirectoryKey], options: [.skipsHiddenFiles])
        var nodes: [VirtualDJNode] = []
        for item in items {
            let directory = (try? item.resourceValues(forKeys: [.isDirectoryKey]))?.isDirectory == true
            let ext = item.pathExtension.lowercased()
            let name = item.deletingPathExtension().lastPathComponent
            if directory {
                let full = item.lastPathComponent
                nodes.append(.init(name: ext == "subfolders" ? name : full, path: item, kind: .folder))
            } else if ext == "vdjfolder" {
                nodes.append(.init(name: name, path: item, kind: .virtualFolder))
            } else if ext == "m3u" || ext == "m3u8" {
                nodes.append(.init(name: name, path: item, kind: .playlist))
            }
        }
        if node.path.lastPathComponent == "History" {
            return nodes.sorted { $0.name.caseInsensitiveCompare($1.name) == .orderedDescending }
        }
        let order = (try? String(contentsOf: node.path.appendingPathComponent("order"), encoding: .utf8)) ?? ""
        var rank: [String: Int] = [:]
        for (i, line) in order.split(whereSeparator: \.isNewline).enumerated() {
            rank[line.trimmingCharacters(in: .whitespaces).lowercased()] = i
        }
        return nodes.sorted {
            let a = rank[$0.name.lowercased()] ?? Int.max, b = rank[$1.name.lowercased()] ?? Int.max
            return a != b ? a < b : $0.name.caseInsensitiveCompare($1.name) == .orderedAscending
        }
    }

    public static func tracks(_ node: VirtualDJNode) throws -> VirtualDJList {
        switch node.kind {
        case .folder: return VirtualDJList()
        case .database, .virtualFolder:
            let reader = XMLReader(folder: node.path.deletingLastPathComponent())
            guard let parser = XMLParser(contentsOf: node.path) else { throw EngineError("The file cannot be read.") }
            parser.delegate = reader
            guard parser.parse() else {
                throw EngineError(parser.parserError?.localizedDescription ?? "The file is not valid XML.")
            }
            let expected = node.kind == .database ? "VirtualDJ_Database" : "VirtualFolder"
            guard reader.isFilter || reader.root == expected else { throw EngineError("This is not a VirtualDJ list.") }
            return VirtualDJList(tracks: reader.tracks, isFilter: reader.isFilter)
        case .playlist:
            let data = try Data(contentsOf: node.path)
            var text = String(data: data, encoding: .utf8)
            if text == nil && node.path.pathExtension.lowercased() == "m3u" {
                text = String(data: data, encoding: .windowsCP1252) ?? String(data: data, encoding: .isoLatin1)
            }
            guard let text else { throw EngineError("The playlist is not valid UTF-8.") }
            return VirtualDJList(tracks: playlist(text, folder: node.path.deletingLastPathComponent()))
        }
    }

    static func playlist(_ text: String, folder: URL) -> [VirtualDJTrack] {
        var result: [VirtualDJTrack] = []
        var title = "", artist = ""
        for line in text.split(whereSeparator: \.isNewline) {
            let line = line.trimmingCharacters(in: CharacterSet.whitespaces.union(CharacterSet(charactersIn: "\u{FEFF}")))
            if line.isEmpty { continue }
            if line.hasPrefix("#EXTINF:") {
                if let comma = line.firstIndex(of: ",") { title = String(line[line.index(after: comma)...]) }
            } else if line.hasPrefix("#EXTVDJ:") {
                let t = tag(line, "title"), a = tag(line, "artist")
                if !t.isEmpty { title = t; artist = a }
            } else if !line.hasPrefix("#") {
                result.append(track(line, title: title, artist: artist, folder: folder))
                title = ""
                artist = ""
            }
        }
        return result
    }

    private static func tag(_ line: String, _ name: String) -> String {
        guard let open = line.range(of: "<\(name)>"),
              let close = line.range(of: "</\(name)>", range: open.upperBound..<line.endIndex) else { return "" }
        var value = String(line[open.upperBound..<close.lowerBound])
        for (entity, character) in [("&lt;", "<"), ("&gt;", ">"), ("&quot;", "\""), ("&apos;", "'"), ("&#39;", "'"), ("&amp;", "&")] {
            value = value.replacingOccurrences(of: entity, with: character)
        }
        return value
    }

    static func track(_ raw: String, title: String, artist: String, folder: URL) -> VirtualDJTrack {
        var path = raw
        var state = VirtualDJTrack.State.ready
        if raw.contains("://") {
            state = .unsupported
        } else if raw.isEmpty || raw.hasPrefix("\\") || raw.dropFirst().hasPrefix(":") || raw.contains("\0") {
            state = .unresolved   // a Windows path, or nothing
        } else {
            if !raw.hasPrefix("/") { path = folder.appendingPathComponent(raw).standardizedFileURL.path }
            state = Self.state(path)
        }
        let file = (path as NSString).lastPathComponent
        let name = !title.isEmpty ? title : (file.isEmpty ? raw : file)
        return VirtualDJTrack(path: path, name: name, artist: artist, state: state)
    }

    static func state(_ path: String) -> VirtualDJTrack.State {
        let fm = FileManager.default
        var directory: ObjCBool = false
        guard fm.fileExists(atPath: path, isDirectory: &directory) else {
            let parts = path.split(separator: "/")
            if parts.count > 2 && parts[0] == "Volumes" && !fm.fileExists(atPath: "/Volumes/\(parts[1])") {
                return .disconnected
            }
            return .missing
        }
        if directory.boolValue || !SongFiles.isAudio(path) { return .unsupported }
        return fm.isReadableFile(atPath: path) ? .ready : .unavailable
    }

    private final class XMLReader: NSObject, XMLParserDelegate {
        let folder: URL
        var root = ""
        var isFilter = false
        var tracks: [VirtualDJTrack] = []
        private var depth = 0
        private var songPath: String?
        private var title = "", artist = ""

        init(folder: URL) { self.folder = folder }

        func parser(_ parser: XMLParser, didStartElement element: String, namespaceURI: String?,
                    qualifiedName: String?, attributes: [String: String] = [:]) {
            if depth == 0 {
                root = element
                if element == "FilterFolder" { isFilter = true }
            } else if depth == 1 && root == "VirtualFolder" && element == "song" {
                tracks.append(VirtualDJLibrary.track(attributes["path"] ?? "", title: attributes["title"] ?? "",
                                                     artist: attributes["artist"] ?? "", folder: folder))
            } else if depth == 1 && root == "VirtualDJ_Database" && element == "Song" {
                songPath = attributes["FilePath"] ?? ""
                title = ""
                artist = ""
            } else if depth == 2 && songPath != nil && element == "Tags" {
                title = attributes["Title"] ?? ""
                artist = attributes["Author"] ?? ""
            }
            depth += 1
        }

        func parser(_ parser: XMLParser, didEndElement element: String, namespaceURI: String?, qualifiedName: String?) {
            depth -= 1
            if depth == 1, element == "Song", let path = songPath {
                tracks.append(VirtualDJLibrary.track(path, title: title, artist: artist, folder: folder))
                songPath = nil
            }
        }
    }
}
