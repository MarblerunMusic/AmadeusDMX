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
            SongPreparationStatuses.Parse(json.Replace("incomplete", "stale"), ["song.wav"]));
        Assert.Throws<System.Text.Json.JsonException>(() => SongPreparationStatuses.Parse(json, ["other.wav"]));
    }
}
