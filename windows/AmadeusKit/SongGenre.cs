using System.Text.Json;
using System.Text.Json.Serialization;

namespace AmadeusKit;

public sealed record SongGenreSnapshot(
    [property: JsonPropertyName("content")] string Content,
    [property: JsonPropertyName("choice")] string? Choice,
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("genres")] string[] Genres,
    [property: JsonPropertyName("estimate")] string? Estimate,
    [property: JsonPropertyName("estimate_state")] string EstimateState,
    [property: JsonPropertyName("estimate_error")] string? EstimateError);

public static class SongGenre
{
    public static Task<SongGenreSnapshot> Read(Workspace workspace, string path, CancellationToken cancellation = default) =>
        Run(workspace, path, new { action = "read" }, cancellation);

    public static Task<SongGenreSnapshot> Change(Workspace workspace, string path, string? choice,
        SongGenreSnapshot expected, CancellationToken cancellation = default) =>
        Run(workspace, path, new
        {
            action = "change", choice,
            expected = new { content = expected.Content, choice = expected.Choice, source = expected.Source },
        }, cancellation);

    static async Task<SongGenreSnapshot> Run(Workspace workspace, string path, object request, CancellationToken cancellation)
    {
        var json = await SongPreview.Run(workspace, path, "amadeus.audio.song_genre", JsonSerializer.Serialize(request), cancellation);
        return Parse(json);
    }

    internal static SongGenreSnapshot Parse(string json)
    {
        var result = JsonSerializer.Deserialize<SongGenreSnapshot>(json);
        if (result is null || result.Content is not { Length: 64 }
            || result.Content.Any(c => c is not (>= '0' and <= '9') and not (>= 'a' and <= 'f'))
            || result.Source is not ("auto" or "manual" or "legacy")
            || result.Genres is not { Length: > 0 } || result.Genres.Any(string.IsNullOrEmpty)
            || result.Genres.Distinct(StringComparer.Ordinal).Count() != result.Genres.Length
            || (result.Source == "auto") != (result.Choice is null)
            || result.Choice is not null && !result.Genres.Contains(result.Choice, StringComparer.Ordinal)
            || result.EstimateState is not ("detected" or "unknown" or "missing" or "error")
            || (result.EstimateState == "detected") != (result.Estimate is not null)
            || result.Estimate is not null && !result.Genres.Contains(result.Estimate, StringComparer.Ordinal)
            || (result.EstimateState == "error") != !string.IsNullOrWhiteSpace(result.EstimateError))
            throw new JsonException("Invalid song genre response.");
        return result;
    }
}
