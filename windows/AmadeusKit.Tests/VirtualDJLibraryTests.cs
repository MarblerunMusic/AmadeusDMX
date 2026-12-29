using System.Security;
using System.Text;
using AmadeusKit.DJ;

namespace AmadeusKit.Tests;

public sealed class VirtualDJLibraryTests
{
    static string Xml(string text) => SecurityElement.Escape(text)!;

    [Fact]
    public void FindsTheHomeAndConnectedDriveSourcesWithoutCreatingAnything()
    {
        using var t = new TempWorkspace();
        var home = Path.Combine(t.Root, "home");
        var drive = Path.Combine(t.Root, "drive");
        t.Write(Path.Combine("home", "database.xml"), "<VirtualDJ_Database />");
        t.Write(Path.Combine("home", "Folders", "order"), "");
        t.Write(Path.Combine("drive", "VirtualDJ", "database.xml"), "<VirtualDJ_Database />");
        var sources = VirtualDJLibrary.Sources(home, [drive, drive, Path.Combine(t.Root, "missing")]);
        Assert.Equal(["Main database", "Virtual folders", drive], sources.Select(source => source.Name));
        Assert.Equal(drive, sources[2].DriveRoot);
        Assert.False(Directory.Exists(Path.Combine(t.Root, "missing")));
    }

    [Fact]
    public void ListsOnlyDirectoriesAndSupportedListFiles()
    {
        using var t = new TempWorkspace();
        t.Write(Path.Combine("nested", "ignored.txt"), "");
        t.Write("first.vdjfolder", "");
        t.Write("second.M3U", "");
        t.Write("third.m3u8", "");
        t.Write("order", "");
        var children = VirtualDJLibrary.Children(t.Root);
        Assert.Equal(["first", "nested", "second", "third"], children.Select(x => x.Name));
        Assert.Equal([VirtualDJListKind.VirtualFolder, VirtualDJListKind.Directory,
            VirtualDJListKind.Playlist, VirtualDJListKind.Playlist], children.Select(x => x.Kind));
    }

    [Fact]
    public void VirtualFolderPreservesOrderDuplicatesAndUnavailableEntries()
    {
        using var t = new TempWorkspace();
        t.Write("ready.mp3", "audio");
        var ready = Path.Combine(t.Root, "ready.mp3");
        var missing = Path.Combine(t.Root, "missing.wav");
        var unsupported = Path.Combine(t.Root, "movie.mp4");
        var content = $"""
            <VirtualFolder>
              <song path="{Xml(ready)}" artist="Artist" title="Title" />
              <song path="{Xml(missing)}" />
              <song path="netsearch://sp123" title="A stream" />
              <song path="{Xml(unsupported)}" />
              <song path="relative.mp3" />
              <song path="{Xml(ready)}" />
            </VirtualFolder>
            """;
        t.Write("my list.vdjfolder", content);
        var file = Path.Combine(t.Root, "my list.vdjfolder");
        var result = VirtualDJLibrary.Read(new("my list", file, VirtualDJListKind.VirtualFolder));
        Assert.Equal([VirtualDJTrackState.Ready, VirtualDJTrackState.Missing, VirtualDJTrackState.Unsupported,
            VirtualDJTrackState.Unsupported, VirtualDJTrackState.Unresolved, VirtualDJTrackState.Ready],
            result.Tracks.Select(x => x.State));
        Assert.Equal("Artist - Title", result.Tracks[0].Name);
        Assert.Equal("A stream", result.Tracks[2].Name);
        Assert.Equal(ready, result.Tracks[0].Path);
        Assert.Equal(ready, result.Tracks[5].Path);
        Assert.Equal(content, File.ReadAllText(file));
    }

    [Fact]
    public void ATrackOnADriveThatIsNotConnectedSaysSo()
    {
        using var t = new TempWorkspace();
        var used = DriveInfo.GetDrives().Select(d => char.ToUpperInvariant(d.Name[0])).ToHashSet();
        var drive = Enumerable.Range('D', 23).Select(c => (char)c).First(c => !used.Contains(c)) + @":\";
        t.Write("my list.vdjfolder", $"""<VirtualFolder><song path="{drive}gone.mp3" /></VirtualFolder>""");
        var track = Assert.Single(VirtualDJLibrary.Read(new("my list", Path.Combine(t.Root, "my list.vdjfolder"),
            VirtualDJListKind.VirtualFolder)).Tracks);
        Assert.Equal((VirtualDJTrackState.Disconnected, drive), (track.State, track.Error));
    }

    [Fact]
    public void DatabaseReadsTagsAndDoesNotInterpretFilterFolders()
    {
        using var t = new TempWorkspace();
        t.Write("song.wav", "audio");
        var path = Path.Combine(t.Root, "song.wav");
        t.Write("database.xml", $"""
            <VirtualDJ_Database Version="2025">
              <Song FilePath="{Xml(path)}"><Tags Author="Performer" Title="Track" /></Song>
              <Song FilePath="netsearch://sp123"><Tags Title="Stream" /></Song>
            </VirtualDJ_Database>
            """);
        var database = VirtualDJLibrary.Read(new("database", Path.Combine(t.Root, "database.xml"), VirtualDJListKind.Database));
        Assert.Equal(["Performer - Track", "Stream"], database.Tracks.Select(t => t.Name));
        Assert.Equal([VirtualDJTrackState.Ready, VirtualDJTrackState.Unsupported], database.Tracks.Select(t => t.State));
        t.Write("filter.vdjfolder", "<FilterFolder filter=\"bpm > 120\" scope=\"all\" />");
        var filter = VirtualDJLibrary.Read(new("filter", Path.Combine(t.Root, "filter.vdjfolder"), VirtualDJListKind.VirtualFolder));
        Assert.True(filter.IsFilter);
        Assert.Empty(filter.Tracks);
    }

    [Fact]
    public void PlaylistResolvesRelativePathsAndPreservesTitles()
    {
        using var t = new TempWorkspace();
        t.Write(Path.Combine("music", "canción.flac"), "audio");
        t.Write("set.m3u8", "#EXTM3U\n#EXTINF:30,Track title\nmusic\\canción.flac\nhttps://example.invalid/song.mp3\n");
        var result = VirtualDJLibrary.Read(new("set", Path.Combine(t.Root, "set.m3u8"), VirtualDJListKind.Playlist));
        if (OperatingSystem.IsWindows())
        {
            Assert.Equal(VirtualDJTrackState.Ready, result.Tracks[0].State);
            Assert.Equal(Path.Combine(t.Root, "music", "canción.flac"), result.Tracks[0].Path);
        }
        Assert.Equal("Track title", result.Tracks[0].Name);
        Assert.Equal(VirtualDJTrackState.Unsupported, result.Tracks[1].State);
    }

    [Fact]
    public void BrokenListsAndInvalidEncodingAreReported()
    {
        using var t = new TempWorkspace();
        t.Write("broken.vdjfolder", "<VirtualFolder><song");
        Assert.ThrowsAny<System.Xml.XmlException>(() =>
            VirtualDJLibrary.Read(new("bad", Path.Combine(t.Root, "broken.vdjfolder"), VirtualDJListKind.VirtualFolder)));
        t.Write("broken-filter.vdjfolder", "<FilterFolder><incomplete");
        Assert.ThrowsAny<System.Xml.XmlException>(() =>
            VirtualDJLibrary.Read(new("bad", Path.Combine(t.Root, "broken-filter.vdjfolder"), VirtualDJListKind.VirtualFolder)));
        File.WriteAllBytes(Path.Combine(t.Root, "bad.m3u8"), [(byte)'a', 0x80, 0x80]);
        Assert.Throws<DecoderFallbackException>(() =>
            VirtualDJLibrary.Read(new("bad", Path.Combine(t.Root, "bad.m3u8"), VirtualDJListKind.Playlist)));
    }

    [Fact]
    public void OlderPlaylistsInTheSystemsEncodingStillOpen()
    {
        using var t = new TempWorkspace();
        File.WriteAllBytes(Path.Combine(t.Root, "old.m3u"), [.. "caf"u8, 0xE9, .. ".mp3"u8]);
        var track = Assert.Single(VirtualDJLibrary.Read(
            new("old", Path.Combine(t.Root, "old.m3u"), VirtualDJListKind.Playlist)).Tracks);
        Assert.EndsWith(".mp3", track.Path);
        Assert.StartsWith("caf", track.Name);
        Assert.DoesNotContain('\uFFFD', track.Name);
    }

    [Fact]
    public void HistoryIsNewestFirstAndNamesItsSongs()
    {
        using var t = new TempWorkspace();
        t.Write(Path.Combine("History", "2026-01-01.m3u"),
            "#EXTVDJ:<time>21:00</time><artist>Me &amp; You</artist><title>Song</title>\ntrack.mp3\n");
        t.Write(Path.Combine("History", "2026-02-01.m3u"), "");
        var lists = VirtualDJLibrary.Children(Path.Combine(t.Root, "History"));
        Assert.Equal(["2026-02-01", "2026-01-01"], lists.Select(list => list.Name));
        Assert.Equal("Me & You - Song", Assert.Single(VirtualDJLibrary.Read(lists[1]).Tracks).Name);
    }

    [Fact]
    public void ListsFollowVirtualDJsSavedOrderAndSubfolderNames()
    {
        using var t = new TempWorkspace();
        t.Write("a.vdjfolder", "");
        t.Write("b.vdjfolder", "");
        t.Write(Path.Combine("c.subfolders", "d.vdjfolder"), "");
        t.Write("order", "c\r\nb\r\n");
        Assert.Equal(["c", "b", "a"], VirtualDJLibrary.Children(t.Root).Select(list => list.Name));
    }

    [Fact]
    public void ExternalDatabasePathsResolveAgainstTheirOwnDrive()
    {
        if (!OperatingSystem.IsWindows()) return;
        using var t = new TempWorkspace();
        var root = Path.GetPathRoot(t.Root)!;
        var relative = t.Root[root.Length..] + "\\song.wav";
        t.Write("song.wav", "audio");
        t.Write("database.xml", $"""<VirtualDJ_Database><Song FilePath="\{Xml(relative)}" /></VirtualDJ_Database>""");
        var item = Assert.Single(VirtualDJLibrary.Read(new("drive", Path.Combine(t.Root, "database.xml"),
            VirtualDJListKind.Database, root)).Tracks);
        Assert.Equal(VirtualDJTrackState.Ready, item.State);
        Assert.Equal(Path.Combine(t.Root, "song.wav"), item.Path);
    }
}
