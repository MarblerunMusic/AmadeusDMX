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
}
