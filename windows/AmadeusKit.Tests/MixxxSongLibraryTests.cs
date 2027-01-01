using AmadeusKit.DJ;
using Microsoft.Data.Sqlite;

namespace AmadeusKit.Tests;

public sealed class MixxxSongLibraryTests
{
    [Fact]
    public void ReadsLibraryPlaylistsAndCratesWithoutChangingMixxx()
    {
        using var t = new TempWorkspace();
        t.Write("song.wav", "audio");
        var dbPath = Path.Combine(t.Root, "mixxxdb.sqlite");
        using (var db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = dbPath, Pooling = false }.ToString()))
        {
            db.Open();
            using var cmd = db.CreateCommand();
            cmd.CommandText = """
                CREATE TABLE track_locations (id INTEGER PRIMARY KEY, location TEXT);
                CREATE TABLE library (id INTEGER PRIMARY KEY, location INTEGER, artist TEXT, title TEXT, mixxx_deleted INTEGER);
                CREATE TABLE Playlists (id INTEGER PRIMARY KEY, name TEXT, position INTEGER, hidden INTEGER);
                CREATE TABLE PlaylistTracks (id INTEGER PRIMARY KEY, playlist_id INTEGER, track_id INTEGER, position INTEGER);
                CREATE TABLE crates (id INTEGER PRIMARY KEY, name TEXT, show INTEGER);
                CREATE TABLE crate_tracks (crate_id INTEGER, track_id INTEGER);
                INSERT INTO track_locations VALUES (1, $ready), (2, $missing);
                INSERT INTO library VALUES (1, 1, 'Artist', 'Title', 0), (2, 2, '', 'Missing', 0), (3, 1, 'Hidden', 'Song', 1);
                INSERT INTO Playlists VALUES (7, 'Set list', 0, 0), (8, 'Internal', 1, 1);
                INSERT INTO PlaylistTracks VALUES (1, 7, 2, 2), (2, 7, 1, 1), (3, 7, 1, 3), (4, 7, 99, 4);
                INSERT INTO crates VALUES (9, 'Favorites', 1), (10, 'Other', 0);
                INSERT INTO crate_tracks VALUES (9, 1), (9, 2);
                """;
            cmd.Parameters.AddWithValue("$ready", Path.Combine(t.Root, "song.wav"));
            cmd.Parameters.AddWithValue("$missing", Path.Combine(t.Root, "missing.mp3"));
            cmd.ExecuteNonQuery();
        }
        var before = File.ReadAllBytes(dbPath);
        Assert.Equal(dbPath, MixxxSongLibrary.FindDatabase([t.Root]));
        var lists = MixxxSongLibrary.Lists(dbPath);
        Assert.Equal(["Library", "Set list", "Favorites", "Other"], lists.Select(list => list.Name));
        var library = MixxxSongLibrary.Read(lists[0]).Tracks;
        Assert.Equal(2, library.Count);
        var playlist = MixxxSongLibrary.Read(lists[1]).Tracks;
        Assert.Equal(["Artist - Title", "Missing", "Artist - Title", ""], playlist.Select(track => track.Name));
        Assert.Equal([VirtualDJTrackState.Ready, VirtualDJTrackState.Missing, VirtualDJTrackState.Ready,
            VirtualDJTrackState.Unresolved], playlist.Select(track => track.State));
        Assert.Equal(2, MixxxSongLibrary.Read(lists[2]).Tracks.Count);
        Assert.Equal(before, File.ReadAllBytes(dbPath));
        Assert.Throws<InvalidDataException>(() => MixxxSongLibrary.Read(new("Removed", dbPath, MixxxListKind.Crate, 999)));
    }

    [Fact]
    public void MissingOrInvalidDatabasesAreNotCreatedOrTreatedAsEmptyLibraries()
    {
        using var t = new TempWorkspace();
        Assert.Null(MixxxSongLibrary.FindDatabase([t.Root]));
        var missing = Path.Combine(t.Root, "mixxxdb.sqlite");
        Assert.Throws<SqliteException>(() => MixxxSongLibrary.Lists(missing));
        Assert.False(File.Exists(missing));
        t.Write("mixxxdb.sqlite", "not a database");
        Assert.Throws<SqliteException>(() => MixxxSongLibrary.Lists(missing));
    }
}
