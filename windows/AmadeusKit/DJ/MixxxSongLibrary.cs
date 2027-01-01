using Microsoft.Data.Sqlite;

namespace AmadeusKit.DJ;

public enum MixxxListKind { Library, Playlist, Crate }
public sealed record MixxxList(string Name, string Database, MixxxListKind Kind, long Id = 0);

/// Read Mixxx's own library, playlists and crates without modifying its database.
public static class MixxxSongLibrary
{
    public static string? FindDatabase(IEnumerable<string>? places = null) =>
        (places ?? MixxxReader.SettingsPlaces()).Select(place => Path.Combine(place, "mixxxdb.sqlite"))
            .FirstOrDefault(File.Exists);

    static SqliteConnection Open(string path)
    {
        var db = new SqliteConnection(new SqliteConnectionStringBuilder
        {
            DataSource = path, Mode = SqliteOpenMode.ReadOnly, Pooling = false,
        }.ToString());
        db.Open();
        return db;
    }

    public static IReadOnlyList<MixxxList> Lists(string database)
    {
        using var db = Open(database);
        using var tx = db.BeginTransaction(deferred: true);
        List<MixxxList> lists = [new("Library", database, MixxxListKind.Library)];
        foreach (var (kind, query) in new[]
        {
            (MixxxListKind.Playlist, "SELECT id, name FROM Playlists WHERE hidden = 0 ORDER BY position, name COLLATE NOCASE, id"),
            (MixxxListKind.Crate, "SELECT id, name FROM crates ORDER BY name COLLATE NOCASE, id"),
        })
        {
            using var cmd = db.CreateCommand();
            cmd.Transaction = tx;
            cmd.CommandText = query;
            using var reader = cmd.ExecuteReader();
            while (reader.Read()) lists.Add(new(reader.GetString(1), database, kind, reader.GetInt64(0)));
        }
        tx.Commit();
        return lists;
    }

    public static VirtualDJContents Read(MixxxList list)
    {
        using var db = Open(list.Database);
        using var tx = db.BeginTransaction(deferred: true);
        if (list.Kind != MixxxListKind.Library)
        {
            using var exists = db.CreateCommand();
            exists.Transaction = tx;
            exists.CommandText = list.Kind == MixxxListKind.Playlist
                ? "SELECT EXISTS(SELECT 1 FROM Playlists WHERE id = $id AND hidden = 0)"
                : "SELECT EXISTS(SELECT 1 FROM crates WHERE id = $id)";
            exists.Parameters.AddWithValue("$id", list.Id);
            if (Convert.ToInt64(exists.ExecuteScalar()) == 0)
                throw new InvalidDataException("This Mixxx list no longer exists. Refresh the song browser.");
        }
        using var cmd = db.CreateCommand();
        cmd.Transaction = tx;
        cmd.CommandText = list.Kind switch
        {
            MixxxListKind.Library => "SELECT p.location, t.artist, t.title FROM library t LEFT JOIN track_locations p ON p.id = t.location "
                + "WHERE COALESCE(t.mixxx_deleted, 0) = 0 ORDER BY t.artist COLLATE NOCASE, t.title COLLATE NOCASE, t.id",
            MixxxListKind.Playlist => "SELECT p.location, t.artist, t.title FROM PlaylistTracks x "
                + "LEFT JOIN library t ON t.id = x.track_id LEFT JOIN track_locations p ON p.id = t.location "
                + "WHERE x.playlist_id = $id ORDER BY x.position, x.id",
            MixxxListKind.Crate => "SELECT p.location, t.artist, t.title FROM crate_tracks x "
                + "LEFT JOIN library t ON t.id = x.track_id LEFT JOIN track_locations p ON p.id = t.location "
                + "WHERE x.crate_id = $id ORDER BY t.artist COLLATE NOCASE, t.title COLLATE NOCASE, t.id",
            _ => throw new ArgumentOutOfRangeException(nameof(list)),
        };
        if (list.Kind != MixxxListKind.Library) cmd.Parameters.AddWithValue("$id", list.Id);
        var rows = new List<(string Path, string Artist, string Title)>();
        using (var reader = cmd.ExecuteReader())
            while (reader.Read())
                rows.Add((reader.IsDBNull(0) ? "" : reader.GetString(0),
                    reader.IsDBNull(1) ? "" : reader.GetString(1), reader.IsDBNull(2) ? "" : reader.GetString(2)));
        tx.Commit();
        var tracks = rows.Select(row =>
        {
            var title = row.Title.Trim();
            var artist = row.Artist.Trim();
            var name = title.Length == 0 ? null : artist.Length == 0 ? title : $"{artist} - {title}";
            return VirtualDJLibrary.ResolveTrack(row.Path, name);
        }).ToArray();
        return new VirtualDJContents(tracks);
    }
}
