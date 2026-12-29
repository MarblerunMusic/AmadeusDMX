using System.Text;
using System.Xml;

namespace AmadeusKit.DJ;

public enum VirtualDJListKind { Directory, VirtualFolder, Playlist, Database }
public enum VirtualDJTrackState { Ready, Missing, Disconnected, Unavailable, Unsupported, Unresolved }

public sealed record VirtualDJList(string Name, string Path, VirtualDJListKind Kind, string? DriveRoot = null);
public sealed record VirtualDJTrack(string Name, string Reference, string? Path, VirtualDJTrackState State, string? Error = null);
public sealed record VirtualDJContents(IReadOnlyList<VirtualDJTrack> Tracks, bool IsFilter = false);

/// Read VirtualDJ's files without changing its library or guessing the results of a filter folder.
public static class VirtualDJLibrary
{
    public static List<VirtualDJList> Sources(string home, IEnumerable<string> driveRoots)
    {
        var result = new List<VirtualDJList>();
        var database = System.IO.Path.Combine(home, "database.xml");
        if (File.Exists(database)) result.Add(new("Main database", database, VirtualDJListKind.Database));
        foreach (var (name, folder) in new[] { ("Virtual folders", "Folders"), ("Playlists", "Playlists"), ("My Lists", "MyLists") })
        {
            var path = System.IO.Path.Combine(home, folder);
            if (Directory.Exists(path)) result.Add(new(name, path, VirtualDJListKind.Directory));
        }
        foreach (var root in driveRoots.Distinct(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal))
        {
            var path = System.IO.Path.Combine(root, "VirtualDJ", "database.xml");
            if (File.Exists(path) && !path.Equals(database, OperatingSystem.IsWindows() ? StringComparison.OrdinalIgnoreCase : StringComparison.Ordinal))
                result.Add(new(root, path, VirtualDJListKind.Database, root));
        }
        return result;
    }

    public static List<VirtualDJList> Children(string directory)
    {
        var folders = Directory.EnumerateDirectories(directory)
            .Select(path => new VirtualDJList(System.IO.Path.GetFileName(path), path, VirtualDJListKind.Directory));
        var lists = Directory.EnumerateFiles(directory).Select(path => (path, ext: System.IO.Path.GetExtension(path)))
            .Where(item => item.ext.Equals(".vdjfolder", StringComparison.OrdinalIgnoreCase)
                || item.ext.Equals(".m3u", StringComparison.OrdinalIgnoreCase)
                || item.ext.Equals(".m3u8", StringComparison.OrdinalIgnoreCase))
            .Select(item => new VirtualDJList(System.IO.Path.GetFileNameWithoutExtension(item.path), item.path,
                item.ext.Equals(".vdjfolder", StringComparison.OrdinalIgnoreCase)
                    ? VirtualDJListKind.VirtualFolder : VirtualDJListKind.Playlist));
        return folders.Concat(lists).OrderBy(item => item.Name, StringComparer.OrdinalIgnoreCase)
            .ThenBy(item => item.Path, StringComparer.Ordinal).ToList();
    }

    public static VirtualDJContents Read(VirtualDJList list) => list.Kind switch
    {
        VirtualDJListKind.VirtualFolder => ReadXml(list, database: false),
        VirtualDJListKind.Database => ReadXml(list, database: true),
        VirtualDJListKind.Playlist => ReadPlaylist(list),
        _ => throw new ArgumentException("Select a VirtualDJ song list, not a folder.", nameof(list)),
    };

    static VirtualDJContents ReadXml(VirtualDJList list, bool database)
    {
        using var stream = new FileStream(list.Path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        using var reader = XmlReader.Create(stream, new XmlReaderSettings { DtdProcessing = DtdProcessing.Prohibit, XmlResolver = null });
        reader.MoveToContent();
        if (!database && reader.LocalName.Equals("FilterFolder", StringComparison.OrdinalIgnoreCase))
        {
            while (reader.Read()) { }
            return new VirtualDJContents([], IsFilter: true);
        }
        var root = database ? "VirtualDJ_Database" : "VirtualFolder";
        if (!reader.LocalName.Equals(root, StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException("This is not a recognised VirtualDJ song list.");
        var tracks = new List<VirtualDJTrack>();
        while (reader.Read())
        {
            if (reader.NodeType != XmlNodeType.Element || reader.Depth != 1
                || !reader.LocalName.Equals("song", StringComparison.OrdinalIgnoreCase)) continue;
            var reference = reader.GetAttribute(database ? "FilePath" : "path") ?? "";
            var title = reader.GetAttribute("title");
            var artist = reader.GetAttribute("artist");
            if (database && !reader.IsEmptyElement)
            {
                using var song = reader.ReadSubtree();
                while (song.Read())
                    if (song.NodeType == XmlNodeType.Element && song.LocalName.Equals("Tags", StringComparison.OrdinalIgnoreCase))
                    {
                        title = song.GetAttribute("Title");
                        artist = song.GetAttribute("Author");
                        break;
                    }
            }
            tracks.Add(Track(reference, DisplayTitle(artist, title), list, relativePlaylist: false));
        }
        return new VirtualDJContents(tracks);
    }

    static VirtualDJContents ReadPlaylist(VirtualDJList list)
    {
        using var stream = new FileStream(list.Path, FileMode.Open, FileAccess.Read, FileShare.ReadWrite | FileShare.Delete);
        using var reader = new StreamReader(stream, new UTF8Encoding(false, true), detectEncodingFromByteOrderMarks: true);
        var tracks = new List<VirtualDJTrack>();
        string? title = null;
        while (reader.ReadLine() is { } line)
        {
            line = line.Trim();
            if (line.Length == 0) continue;
            if (line.StartsWith("#EXTINF:", StringComparison.OrdinalIgnoreCase))
            {
                var comma = line.IndexOf(',');
                title = comma < 0 ? null : line[(comma + 1)..].Trim();
            }
            else if (!line.StartsWith('#'))
            {
                tracks.Add(Track(line, title, list, relativePlaylist: true));
                title = null;
            }
        }
        return new VirtualDJContents(tracks);
    }

    static string? DisplayTitle(string? artist, string? title)
    {
        title = title?.Trim();
        artist = artist?.Trim();
        if (string.IsNullOrEmpty(title)) return null;
        return string.IsNullOrEmpty(artist) ? title : $"{artist} - {title}";
    }

    static VirtualDJTrack Track(string reference, string? title, VirtualDJList list, bool relativePlaylist)
    {
        reference = reference.Trim();
        var name = string.IsNullOrWhiteSpace(title) ? reference : title;
        if (reference.Length == 0)
            return new VirtualDJTrack(name, reference, null, VirtualDJTrackState.Unresolved);
        if (reference.Contains("://", StringComparison.Ordinal))
            return new VirtualDJTrack(name, reference, null, VirtualDJTrackState.Unsupported);
        try
        {
            string path;
            if (System.IO.Path.IsPathFullyQualified(reference))
                path = System.IO.Path.GetFullPath(reference);
            else if (list.DriveRoot is not null && reference.StartsWith('\\') && !reference.StartsWith("\\\\"))
                path = System.IO.Path.GetFullPath(reference.TrimStart('\\'), list.DriveRoot);
            else if (relativePlaylist && !System.IO.Path.IsPathRooted(reference))
                path = System.IO.Path.GetFullPath(reference, System.IO.Path.GetDirectoryName(list.Path)!);
            else
                return new VirtualDJTrack(name, reference, null, VirtualDJTrackState.Unresolved);
            if (string.IsNullOrWhiteSpace(title)) name = System.IO.Path.GetFileName(path);
            var extension = System.IO.Path.GetExtension(path).TrimStart('.').ToLowerInvariant();
            if (!Resolver.Audio.Contains(extension))
                return new VirtualDJTrack(name, reference, path, VirtualDJTrackState.Unsupported);
            try
            {
                if ((File.GetAttributes(path) & FileAttributes.Directory) != 0)
                    return new VirtualDJTrack(name, reference, path, VirtualDJTrackState.Unsupported);
                return new VirtualDJTrack(name, reference, path, VirtualDJTrackState.Ready);
            }
            catch (Exception error) when (error is FileNotFoundException or DirectoryNotFoundException)
            {
                var drive = System.IO.Path.GetPathRoot(path);
                return new VirtualDJTrack(name, reference, path, Directory.Exists(drive)
                    ? VirtualDJTrackState.Missing : VirtualDJTrackState.Disconnected,
                    Directory.Exists(drive) ? null : drive);
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or System.Security.SecurityException)
            {
                return new VirtualDJTrack(name, reference, path, VirtualDJTrackState.Unavailable, error.Message);
            }
        }
        catch (Exception error) when (error is ArgumentException or NotSupportedException or PathTooLongException)
        {
            return new VirtualDJTrack(name, reference, null, VirtualDJTrackState.Unresolved, error.Message);
        }
    }
}
