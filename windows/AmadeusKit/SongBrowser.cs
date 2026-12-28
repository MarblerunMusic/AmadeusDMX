namespace AmadeusKit;

public sealed record SongFolder(string Name, string Path);

/// Local folders and supported audio files, one directory at a time.
public static class SongBrowser
{
    public static List<SongFolder> Drives() => DriveInfo.GetDrives()
        .Select(d => new SongFolder(d.Name, d.Name))
        .OrderBy(d => d.Name, StringComparer.OrdinalIgnoreCase)
        .ToList();

    public static List<SongFolder> Folders(string path) => Directory.EnumerateDirectories(path)
        .OrderBy(p => System.IO.Path.GetFileName(p), StringComparer.OrdinalIgnoreCase)
        .ThenBy(p => p, StringComparer.Ordinal)
        .Select(p => new SongFolder(System.IO.Path.GetFileName(p), p))
        .ToList();

    public static List<string> Songs(string path) => Directory.EnumerateFiles(path)
        .Where(p => DJ.Resolver.Audio.Contains(System.IO.Path.GetExtension(p).TrimStart('.').ToLowerInvariant()))
        .OrderBy(p => System.IO.Path.GetFileName(p), StringComparer.OrdinalIgnoreCase)
        .ThenBy(p => p, StringComparer.Ordinal)
        .ToList();
}
