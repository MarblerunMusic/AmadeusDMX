using System.Buffers.Binary;
using Microsoft.Data.Sqlite;

namespace AmadeusKit.DJ;

public sealed record DjayPlaylist(string Name, string Database, string Key);

/// Read djay's local song locations without changing its media library.
public static class DjaySongLibrary
{
    public static string? FindDatabase(IEnumerable<string>? places = null) =>
        (places ?? DjayReader<object>.LibraryPlaces()).FirstOrDefault(File.Exists);

    public static VirtualDJContents Read(string database)
    {
        using var db = Open(database);
        using var cmd = db.CreateCommand();
        cmd.CommandText = "SELECT data FROM database2 WHERE collection = 'localMediaItemLocations'";
        using var reader = cmd.ExecuteReader();
        List<VirtualDJTrack> tracks = [];
        while (reader.Read()) tracks.Add(Local(Blob(reader)));
        return new VirtualDJContents(tracks.OrderBy(track => track.Name, StringComparer.CurrentCultureIgnoreCase)
            .ThenBy(track => track.Reference, StringComparer.Ordinal).ToArray());
    }

    static SqliteConnection Open(string database)
    {
        var db = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = database, Mode = SqliteOpenMode.ReadOnly, Pooling = false,
        }.ToString());
        db.Open();
        return db;
    }

    public static IReadOnlyList<DjayPlaylist> Playlists(string database)
    {
        using var db = Open(database);
        using var cmd = db.CreateCommand();
        cmd.CommandText = "SELECT d.key, i.name FROM database2 d JOIN secondaryIndex_mediaItemPlaylistIndex i ON i.rowid = d.rowid "
            + "WHERE d.collection = 'mediaItemPlaylists' AND d.key <> 'mediaItemPlaylist-root' ORDER BY i.name COLLATE NOCASE, d.key";
        using var reader = cmd.ExecuteReader();
        List<DjayPlaylist> result = [];
        while (reader.Read()) result.Add(new(reader.GetString(1), database, reader.GetString(0)));
        return result;
    }

    public static VirtualDJContents Read(DjayPlaylist playlist)
    {
        using var db = Open(playlist.Database);
        using var tx = db.BeginTransaction(deferred: true);
        using var exists = db.CreateCommand();
        exists.Transaction = tx;
        exists.CommandText = "SELECT EXISTS(SELECT 1 FROM database2 WHERE collection = 'mediaItemPlaylists' AND key = $key)";
        exists.Parameters.AddWithValue("$key", playlist.Key);
        if (Convert.ToInt64(exists.ExecuteScalar()) == 0)
            throw new InvalidDataException("This djay playlist no longer exists. Refresh the song browser.");
        using var pages = db.CreateCommand();
        pages.Transaction = tx;
        pages.CommandText = "SELECT pageKey, prevPageKey, count, data FROM view_mediaItemPlaylistView_page WHERE \"group\" = $key";
        pages.Parameters.AddWithValue("$key", playlist.Key);
        var links = new Dictionary<string, (string? Previous, byte[] Data, int Count)>();
        using (var reader = pages.ExecuteReader())
            while (reader.Read())
                links.Add(reader.GetString(0), (reader.IsDBNull(1) ? null : reader.GetString(1), Blob(reader, 3), reader.GetInt32(2)));
        List<long> ids = [];
        string? previous = null;
        while (links.Count > 0)
        {
            var next = links.Where(pair => pair.Value.Previous == previous).ToArray();
            if (next.Length != 1) throw new InvalidDataException("The djay playlist page order is invalid.");
            var (key, page) = next[0];
            if (page.Count < 0 || page.Data.Length != (long)page.Count * sizeof(long))
                throw new InvalidDataException("The djay playlist page is invalid.");
            for (var offset = 0; offset < page.Data.Length; offset += sizeof(long))
                ids.Add(BinaryPrimitives.ReadInt64LittleEndian(page.Data.AsSpan(offset, sizeof(long))));
            links.Remove(key);
            previous = key;
        }
        List<VirtualDJTrack> tracks = [];
        foreach (var id in ids)
        {
            using var item = db.CreateCommand();
            item.Transaction = tx;
            item.CommandText = "SELECT data FROM database2 WHERE rowid = $id AND collection = 'mediaItemPlaylistItems'";
            item.Parameters.AddWithValue("$id", id);
            if (item.ExecuteScalar() is not byte[] record || Field(record, "playlistUUID") != playlist.Key
                || Field(record, "mediaItemUUID") is not { Length: > 0 } trackKey)
                throw new InvalidDataException("A djay playlist item is invalid.");
            using var location = db.CreateCommand();
            location.Transaction = tx;
            location.CommandText = "SELECT collection, data FROM database2 WHERE key = $key "
                + "AND collection IN ('localMediaItemLocations', 'globalMediaItemLocations')";
            location.Parameters.AddWithValue("$key", trackKey);
            using var reader = location.ExecuteReader();
            var found = new List<(string Collection, byte[] Data)>();
            while (reader.Read()) found.Add((reader.GetString(0), Blob(reader, 1)));
            if (found.Count != 1) tracks.Add(new("", "", null, VirtualDJTrackState.Unresolved));
            else if (found[0].Collection == "localMediaItemLocations") tracks.Add(Local(found[0].Data));
            else
            {
                var fields = DjayStreams.Fields(found[0].Data);
                tracks.Add(new(Name(fields.Text) ?? "", fields.Uris.FirstOrDefault() ?? "", null,
                    VirtualDJTrackState.Unsupported, "streaming"));
            }
        }
        tx.Commit();
        return new VirtualDJContents(tracks);
    }

    static byte[] Blob(SqliteDataReader reader, int ordinal = 0) =>
        !reader.IsDBNull(ordinal) && reader.GetValue(ordinal) is byte[] data
            ? data : throw new InvalidDataException("A djay record is not readable.");

    static string? Field(byte[] data, string key)
    {
        var strings = DjayStreams.Scan(data, 0);
        var values = strings.Zip(strings.Skip(1), (value, name) => (value, name))
            .Where(pair => pair.value.End == pair.name.Start && pair.name.Text == key)
            .Select(pair => pair.value.Text).Distinct(StringComparer.Ordinal).ToArray();
        return values.Length == 1 ? values[0] : null;
    }

    static string? Name(Dictionary<string, string> text)
    {
        var title = text.GetValueOrDefault("title", "").Trim();
        var artist = text.GetValueOrDefault("artist", "").Trim();
        return title.Length == 0 ? null : artist.Length == 0 ? title : $"{artist} - {title}";
    }

    static VirtualDJTrack Local(byte[] data)
    {
        var name = Name(DjayStreams.Fields(data).Text);
        var urls = DjayLibrary.Strings(data).Where(s => s.StartsWith("file://", StringComparison.OrdinalIgnoreCase))
            .Distinct(StringComparer.Ordinal).ToArray();
        return urls.Length != 1 || Paths.FromFileUrl(urls[0], OperatingSystem.IsWindows()) is not { } path
            ? new(name ?? "", string.Join(", ", urls), null, VirtualDJTrackState.Unresolved)
            : VirtualDJLibrary.ResolveTrack(path, name);
    }
}
