using System.Text.Json;

namespace AmadeusKit.Tests;

public sealed class SongPreviewTests
{
    [Fact]
    public void EverySongSectionHasADistinctColor()
    {
        string[] names = ["intro", "verse", "prechorus", "chorus", "bridge", "instrumental",
            "drop", "outro", "groove", "buildup", "breakdown"];
        for (var i = 0; i < names.Length; i++)
            for (var j = i + 1; j < names.Length; j++)
                Assert.True(System.Numerics.Vector3.Distance(Sections.SongColor(names[i]), Sections.SongColor(names[j])) >= 0.2f,
                    $"{names[i]} and {names[j]} are too similar");
    }

    [Fact]
    public void ReadsAValidPreviewAndRejectsBrokenWaveformsAndSections()
    {
        var source = Path.GetFullPath("song.wav");
        string Preview(double duration, float[] peaks, object[] sections) => JsonSerializer.Serialize(new
        {
            source, duration, peaks, sections, form = "ready", error = (string?)null,
            snapshot = new { content = new string('a', 64), location = new string('b', 64), duration = 2, saved = (object?)null },
        });
        var valid = Preview(2, [0, 0.5f, 1], [new { start = 0.1, end = 1.5, name = "verse", manual = true }]);
        var data = SongPreview.Parse(valid);
        Assert.Equal(source, data.Source);
        Assert.True(data.Sections[0].Manual);
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(0, [0.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [1.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [0.5f],
            [new { start = 1.0, end = 0.5, name = "verse", manual = true }])));
    }

    [Fact]
    public void SectionRequestKeepsTheWorkerSnapshotAndSelectedTimes()
    {
        var saved = new SongLoadedEdits(new SongSavedEdits(12, [new SongEditInterval(1, 4, "verse")]), "copy");
        var snapshot = new SongEditSnapshot(new string('a', 64), new string('b', 64), 12, saved);
        var selected = new SongPreviewSection(1, 4, "verse", true);
        using var request = JsonDocument.Parse(JsonSerializer.Serialize(new { snapshot, selected, name = (string?)null }));
        var root = request.RootElement;
        Assert.Equal("copy", root.GetProperty("snapshot").GetProperty("saved").GetProperty("scope").GetString());
        Assert.Equal(1, root.GetProperty("selected").GetProperty("start").GetDouble());
        Assert.True(root.GetProperty("selected").GetProperty("manual").GetBoolean());
        Assert.Equal(JsonValueKind.Null, root.GetProperty("name").ValueKind);
    }
}
