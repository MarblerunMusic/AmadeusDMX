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
}
