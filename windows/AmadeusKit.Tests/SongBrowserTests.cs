namespace AmadeusKit.Tests;

public sealed class SongBrowserTests
{
    [Fact]
    public void ListsOnlySupportedAudioInTheSelectedFolder()
    {
        using var t = new TempWorkspace();
        t.Write("Z.MP3", "");
        t.Write("a.flac", "");
        t.Write("middle.m4a", "");
        t.Write("not-a-song.txt", "");
        t.Write(Path.Combine("nested", "inside.wav"), "");
        Assert.Equal(["a.flac", "middle.m4a", "Z.MP3"], SongBrowser.Songs(t.Root).Select(Path.GetFileName));
    }

    [Fact]
    public void ListsImmediateFoldersInNameOrder()
    {
        using var t = new TempWorkspace();
        t.Write(Path.Combine("z", "nested", "song.wav"), "");
        t.Write(Path.Combine("A", "song.wav"), "");
        var folders = SongBrowser.Folders(t.Root);
        Assert.Equal(["A", "z"], folders.Select(f => f.Name));
        Assert.Equal(Path.Combine(t.Root, "A"), folders[0].Path);
    }

    [Fact]
    public void MissingFoldersAreReportedRatherThanLookingEmpty()
    {
        using var t = new TempWorkspace();
        var missing = Path.Combine(t.Root, "missing");
        Assert.Throws<DirectoryNotFoundException>(() => SongBrowser.Folders(missing));
        Assert.Throws<DirectoryNotFoundException>(() => SongBrowser.Songs(missing));
    }

    [Fact]
    public void FavoriteFoldersSurviveReloadWithoutDuplicatesAndCanBeRemoved()
    {
        using var t = new TempWorkspace();
        var store = new SongFolderFavorites(t.Root);
        var folder = Path.Combine(t.Root, "music");
        var missing = Path.Combine(t.Root, "unplugged", "music");
        var paths = store.Add(store.Load(), folder + Path.DirectorySeparatorChar);
        paths = store.Add(paths, folder);
        paths = store.Add(paths, missing);
        Assert.Equal([folder, missing], new SongFolderFavorites(t.Root).Load());
        Assert.True(store.Contains(paths, folder));
        if (OperatingSystem.IsWindows()) Assert.True(store.Contains(paths, folder.ToUpperInvariant()));
        store.Remove(paths, folder);
        Assert.Equal([missing], new SongFolderFavorites(t.Root).Load());
    }

    [Fact]
    public void InvalidFavoriteStorageIsReportedInsteadOfOverwritten()
    {
        using var t = new TempWorkspace();
        t.Write("song-folder-favorites.json", "[null]");
        var store = new SongFolderFavorites(t.Root);
        Assert.Throws<System.Text.Json.JsonException>(() => store.Load());
        Assert.Equal("[null]", File.ReadAllText(Path.Combine(t.Root, "song-folder-favorites.json")));
        Assert.Throws<ArgumentException>(() => store.Add([], "relative"));
    }

    [Fact]
    public void FavoriteSaveFailureIsReported()
    {
        using var t = new TempWorkspace();
        t.Write("not-a-directory", "");
        var store = new SongFolderFavorites(Path.Combine(t.Root, "not-a-directory"));
        Assert.ThrowsAny<IOException>(() => store.Add([], t.Root));
        Assert.Equal("", File.ReadAllText(Path.Combine(t.Root, "not-a-directory")));
    }

    [Fact]
    public void PreparationStatusAcceptsSpecificCacheProblemsAndRejectsUnknownOnes()
    {
        const string json = """[{"path":"song.wav","analysis":"stale","stems":"incomplete","error":null}]""";
        var result = Assert.Single(SongPreparationStatuses.Parse(json, ["song.wav"]));
        Assert.Equal("stale", result.Analysis);
        Assert.Equal("incomplete", result.Stems);
        Assert.Throws<System.Text.Json.JsonException>(() =>
            SongPreparationStatuses.Parse(json.Replace("incomplete", "unknown"), ["song.wav"]));
        Assert.Throws<System.Text.Json.JsonException>(() => SongPreparationStatuses.Parse(json, ["other.wav"]));
    }

    [Fact]
    public void PreparationStorageValidatesPathsSizesAndUnavailableSpace()
    {
        const string json = """{"files":[{"path":"song.wav","stem_bytes":123,"error":null}],"free_bytes":456,"free_error":null}""";
        var estimate = SongStorageEstimate.Parse(json, ["song.wav"]);
        Assert.Equal(123, Assert.Single(estimate.Files).StemBytes);
        Assert.Equal(456, estimate.FreeBytes);
        Assert.Throws<System.Text.Json.JsonException>(() => SongStorageEstimate.Parse(json, ["other.wav"]));
        Assert.Throws<System.Text.Json.JsonException>(() => SongStorageEstimate.Parse(json.Replace("123", "-1"), ["song.wav"]));
        Assert.Throws<System.Text.Json.JsonException>(() => SongStorageEstimate.Parse(json.Replace("456", "null"), ["song.wav"]));
        Assert.Throws<System.Text.Json.JsonException>(() => SongStorageEstimate.Parse(json.Replace(@",""stem_bytes"":123", ""), ["song.wav"]));
        var unavailable = json.Replace("456", "null").Replace(@"""free_error"":null", @"""free_error"":""disk unavailable""");
        Assert.Equal("disk unavailable", SongStorageEstimate.Parse(unavailable, ["song.wav"]).FreeError);
    }

    [Fact]
    public async Task PreparationStorageReadsARealFileWithoutCreatingACache()
    {
        var root = EditorWorkspace.RepoRoot;
        var python = Environment.GetEnvironmentVariable("AMADEUS_TEST_PYTHON") ?? Workspace.VenvPython(root);
        if (!File.Exists(python)) return;
        using var temp = new TempWorkspace();
        var song = Path.Combine(temp.Root, "song.wav");
        using (var writer = new BinaryWriter(File.Create(song)))
        {
            writer.Write("RIFF"u8); writer.Write(36 + 16000); writer.Write("WAVEfmt "u8);
            writer.Write(16); writer.Write((short)1); writer.Write((short)1);
            writer.Write(8000); writer.Write(16000); writer.Write((short)2); writer.Write((short)16);
            writer.Write("data"u8); writer.Write(16000); writer.Write(new byte[16000]);
        }
        var workspace = new Workspace(root, temp.Root, python);
        var estimate = await SongStorageEstimate.Read(workspace, [song], CancellationToken.None);
        Assert.Equal(176400, Assert.Single(estimate.Files).StemBytes);
        Assert.True(estimate.FreeBytes > 0);
        Assert.False(Directory.Exists(Path.Combine(temp.Root, ".cache")));
        using var cancelled = new CancellationTokenSource();
        cancelled.Cancel();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(
            () => SongStorageEstimate.Read(workspace, [song], cancelled.Token));
    }

    [Fact]
    public void PreparationStorageTotalsExcludeCachedAndUnrequestedRetrySteps()
    {
        var estimate = new SongStorageEstimate(
            [new("cached.wav", 0, null), new("new.wav", 1200, null), new("unknown.wav", null, null)], 5000, null);
        Assert.Equal((1200m, 1), estimate.InstrumentTotals());
        Assert.Equal((0m, 1), estimate.InstrumentTotals(
            new HashSet<string>(["cached.wav", "unknown.wav"], StringComparer.OrdinalIgnoreCase)));
        Assert.Equal((0m, 0), estimate.InstrumentTotals(new HashSet<string>()));
    }
}
