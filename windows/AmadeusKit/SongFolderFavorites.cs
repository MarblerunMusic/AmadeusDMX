using System.Text.Json;

namespace AmadeusKit;

/// Folder shortcuts are independent of disposable song analysis and remain even when a drive is disconnected.
public sealed class SongFolderFavorites(string dataFolder)
{
    readonly string _file = Path.Combine(dataFolder, "song-folder-favorites.json");
    static readonly StringComparer PathComparer = OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal;

    static string Normalize(string path)
    {
        if (string.IsNullOrWhiteSpace(path) || !Path.IsPathFullyQualified(path))
            throw new ArgumentException("A favourite must be an absolute folder path.", nameof(path));
        return Path.TrimEndingDirectorySeparator(Path.GetFullPath(path));
    }

    public List<string> Load()
    {
        string json;
        try { json = File.ReadAllText(_file); }
        catch (FileNotFoundException) { return []; }
        catch (DirectoryNotFoundException) { return []; }
        var saved = JsonSerializer.Deserialize<List<string>>(json) ?? throw new JsonException("Invalid folder favourites.");
        var paths = new List<string>();
        foreach (var path in saved)
        {
            if (path is null) throw new JsonException("Invalid folder favourite path.");
            try
            {
                var normalized = Normalize(path);
                if (!paths.Contains(normalized, PathComparer)) paths.Add(normalized);
            }
            catch (ArgumentException e) { throw new JsonException("Invalid folder favourite path.", e); }
        }
        return paths;
    }

    public bool Contains(IEnumerable<string> favorites, string path) => favorites.Contains(Normalize(path), PathComparer);

    public List<string> Add(IEnumerable<string> favorites, string path)
    {
        var result = favorites.ToList();
        var normalized = Normalize(path);
        if (result.Contains(normalized, PathComparer)) return result;
        result.Add(normalized);
        Save(result);
        return result;
    }

    public List<string> Remove(IEnumerable<string> favorites, string path)
    {
        var normalized = Normalize(path);
        var result = favorites.Where(p => !PathComparer.Equals(p, normalized)).ToList();
        Save(result);
        return result;
    }

    void Save(List<string> paths) => Files.WriteAtomic(_file, JsonSerializer.SerializeToUtf8Bytes(paths, new JsonSerializerOptions { WriteIndented = true }));
}
