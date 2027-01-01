using System.Text;
using AmadeusKit.DJ;
using Microsoft.Data.Sqlite;

namespace AmadeusKit.Tests;

public sealed class DjaySongLibraryTests
{
    static byte[] Record(string title, string artist, params string[] urls) =>
        Encoding.UTF8.GetBytes(string.Concat(urls.Select(url => $"\u0008{url}\0"))
            + $"\u0008{title}\0\u0008title\0\u0008{artist}\0\u0008artist\0");

    static byte[] Item(string list, string song) =>
        Encoding.UTF8.GetBytes($"\u0008{list}\0\u0008playlistUUID\0\u0008{song}\0\u0008mediaItemUUID\0");

    [Fact]
    public void ReadsLocalSongsWithoutChangingTheDjayLibrary()
    {
        using var t = new TempWorkspace();
        t.Write("song.wav", "audio");
        var dbPath = Path.Combine(t.Root, "MediaLibrary.db");
        var song = Path.Combine(t.Root, "song.wav");
        var ready = OperatingSystem.IsWindows()
            ? "file:///" + song.Replace("\\", "%5C").Replace(" ", "%20")
            : new Uri(song).AbsoluteUri;
        var missing = new Uri(Path.Combine(t.Root, "missing.mp3")).AbsoluteUri;
        using (var db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = dbPath, Pooling = false }.ToString()))
        {
            db.Open();
            using var cmd = db.CreateCommand();
            cmd.CommandText = """
                CREATE TABLE database2 (collection TEXT, data BLOB);
                INSERT INTO database2 VALUES ('localMediaItemLocations', $ready), ('localMediaItemLocations', $missing),
                    ('localMediaItemLocations', $ambiguous), ('localMediaItemLocations', $unresolved),
                    ('globalMediaItemLocations', $stream);
                """;
            cmd.Parameters.AddWithValue("$ready", Record("Song", "Artist", ready));
            cmd.Parameters.AddWithValue("$missing", Record("Missing", "", missing));
            cmd.Parameters.AddWithValue("$ambiguous", Record("Ambiguous", "", ready, missing));
            cmd.Parameters.AddWithValue("$unresolved", Record("Unresolved", ""));
            cmd.Parameters.AddWithValue("$stream", Record("Stream", "", "spotify:track:abc"));
            cmd.ExecuteNonQuery();
        }
        var before = File.ReadAllBytes(dbPath);
        Assert.Equal(dbPath, DjaySongLibrary.FindDatabase([dbPath]));
        var tracks = DjaySongLibrary.Read(dbPath).Tracks;
        Assert.Equal(["Ambiguous", "Artist - Song", "Missing", "Unresolved"], tracks.Select(t => t.Name));
        Assert.Equal([VirtualDJTrackState.Unresolved, VirtualDJTrackState.Ready, VirtualDJTrackState.Missing,
            VirtualDJTrackState.Unresolved], tracks.Select(t => t.State));
        Assert.Equal(Path.Combine(t.Root, "song.wav"), tracks[1].Path);
        Assert.Equal(before, File.ReadAllBytes(dbPath));
    }

    [Fact]
    public void MissingCorruptAndUnrecognizedDatabasesAreReported()
    {
        using var t = new TempWorkspace();
        var path = Path.Combine(t.Root, "MediaLibrary.db");
        Assert.Null(DjaySongLibrary.FindDatabase([path]));
        Assert.Throws<SqliteException>(() => DjaySongLibrary.Read(path));
        Assert.False(File.Exists(path));
        t.Write("MediaLibrary.db", "not a database");
        Assert.Throws<SqliteException>(() => DjaySongLibrary.Read(path));
    }

    [Fact]
    public void ReadsPlaylistPagesInOrderAndDoesNotPrepareStreams()
    {
        using var t = new TempWorkspace();
        t.Write("song.wav", "audio");
        var dbPath = Path.Combine(t.Root, "MediaLibrary.db");
        using (var db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = dbPath, Pooling = false }.ToString()))
        {
            db.Open();
            using var cmd = db.CreateCommand();
            cmd.CommandText = """
                CREATE TABLE database2 (rowid INTEGER PRIMARY KEY, collection TEXT, key TEXT, data BLOB);
                CREATE TABLE secondaryIndex_mediaItemPlaylistIndex (rowid INTEGER, name TEXT);
                CREATE TABLE view_mediaItemPlaylistView_page (pageKey TEXT, "group" TEXT, prevPageKey TEXT, count INTEGER, data BLOB);
                INSERT INTO database2 VALUES
                    (1, 'mediaItemPlaylists', 'mediaItemPlaylist-root', X'01'),
                    (2, 'mediaItemPlaylists', 'playlist', X'01'),
                    (10, 'mediaItemPlaylistItems', 'item-a', $a),
                    (11, 'mediaItemPlaylistItems', 'item-b', $b),
                    (12, 'mediaItemPlaylistItems', 'item-c', $a),
                    (20, 'localMediaItemLocations', 'local', $local),
                    (21, 'globalMediaItemLocations', 'stream', $stream);
                INSERT INTO secondaryIndex_mediaItemPlaylistIndex VALUES (1, 'Playlists'), (2, 'My set');
                INSERT INTO view_mediaItemPlaylistView_page VALUES
                    ('second', 'playlist', 'first', 2, $second),
                    ('first', 'playlist', NULL, 1, $first);
                """;
            cmd.Parameters.AddWithValue("$a", Item("playlist", "local"));
            cmd.Parameters.AddWithValue("$b", Item("playlist", "stream"));
            cmd.Parameters.AddWithValue("$local", Record("Song", "Artist", new Uri(Path.Combine(t.Root, "song.wav")).AbsoluteUri));
            cmd.Parameters.AddWithValue("$stream", Record("Stream", "DJ", "spotify:track:abc"));
            cmd.Parameters.AddWithValue("$first", BitConverter.GetBytes(10L));
            cmd.Parameters.AddWithValue("$second", BitConverter.GetBytes(11L).Concat(BitConverter.GetBytes(12L)).ToArray());
            cmd.ExecuteNonQuery();
        }
        var before = File.ReadAllBytes(dbPath);
        var list = Assert.Single(DjaySongLibrary.Playlists(dbPath));
        Assert.Equal("My set", list.Name);
        var tracks = DjaySongLibrary.Read(list).Tracks;
        Assert.Equal(["Artist - Song", "DJ - Stream", "Artist - Song"], tracks.Select(track => track.Name));
        Assert.Equal([VirtualDJTrackState.Ready, VirtualDJTrackState.Unsupported, VirtualDJTrackState.Ready],
            tracks.Select(track => track.State));
        Assert.Equal("streaming", tracks[1].Error);
        Assert.Equal(before, File.ReadAllBytes(dbPath));
        Assert.Throws<InvalidDataException>(() => DjaySongLibrary.Read(new DjayPlaylist("Missing", dbPath, "removed")));
        using (var db = new SqliteConnection(new SqliteConnectionStringBuilder { DataSource = dbPath, Pooling = false }.ToString()))
        {
            db.Open();
            using var cmd = db.CreateCommand();
            cmd.CommandText = "UPDATE view_mediaItemPlaylistView_page SET prevPageKey = 'missing' WHERE pageKey = 'second'";
            cmd.ExecuteNonQuery();
        }
        Assert.Throws<InvalidDataException>(() => DjaySongLibrary.Read(list));
    }
}
