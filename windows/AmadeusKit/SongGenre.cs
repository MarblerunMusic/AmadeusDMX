using System.Diagnostics;
using System.Text;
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
    [property: JsonPropertyName("estimate_error")] string? EstimateError,
    [property: JsonPropertyName("identity")] string Identity);

public sealed record SongGenreResult(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("snapshot")] SongGenreSnapshot? Snapshot,
    [property: JsonPropertyName("error")] string? Error);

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

    public static async Task ReadBatch(Workspace workspace, IReadOnlyList<string> paths,
        Action<SongGenreResult> received, CancellationToken cancellation)
    {
        cancellation.ThrowIfCancellationRequested();
        if (paths.Count == 0) return;
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8,
            StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("amadeus.audio.song_genre");
        start.ArgumentList.Add("--batch");
        foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        using var process = Process.Start(start) ?? throw new InvalidOperationException("The genre reader did not start.");
        void Stop()
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
        using var registration = cancellation.Register(Stop);
        var error = process.StandardError.ReadToEndAsync(cancellation);
        try
        {
            await process.StandardInput.WriteAsync(JsonSerializer.Serialize(paths).AsMemory(), cancellation);
            process.StandardInput.Close();
            try { await ReadBatchResults(process.StandardOutput, paths, received, cancellation); }
            catch (JsonException ex)
            {
                Stop();
                await process.WaitForExitAsync(cancellation);
                var details = await error;
                if (!string.IsNullOrWhiteSpace(details))
                    throw new InvalidOperationException($"Genre reader failed: {details.Trim()}", ex);
                throw;
            }
            await process.WaitForExitAsync(cancellation);
            var stderr = await error;
            if (process.ExitCode != 0) throw new InvalidOperationException($"Genre reader failed: {stderr.Trim()}");
        }
        finally { Stop(); }
    }

    internal static async Task ReadBatchResults(TextReader output, IReadOnlyList<string> paths,
        Action<SongGenreResult> received, CancellationToken cancellation)
    {
        var index = 0;
        while (await output.ReadLineAsync(cancellation) is { } line)
        {
            var result = JsonSerializer.Deserialize<SongGenreResult>(line);
            if (result is null || index >= paths.Count || result.Path != paths[index]
                || (result.Snapshot is null) == string.IsNullOrWhiteSpace(result.Error))
                throw new JsonException("Invalid song genre batch response.");
            if (result.Snapshot is { } snapshot) Validate(snapshot);
            index++;
            received(result);
        }
        if (index != paths.Count) throw new JsonException("The genre reader returned incomplete results.");
    }

    static async Task<SongGenreSnapshot> Run(Workspace workspace, string path, object request, CancellationToken cancellation)
    {
        var json = await SongPreview.Run(workspace, path, "amadeus.audio.song_genre", JsonSerializer.Serialize(request), cancellation);
        return Parse(json);
    }

    internal static SongGenreSnapshot Parse(string json)
    {
        var result = JsonSerializer.Deserialize<SongGenreSnapshot>(json);
        return Validate(result);
    }

    static SongGenreSnapshot Validate(SongGenreSnapshot? result)
    {
        if (result is null || result.Content is not { Length: 64 }
            || result.Content.Any(c => c is not (>= '0' and <= '9') and not (>= 'a' and <= 'f'))
            || result.Identity is not { Length: 64 }
            || result.Identity.Any(c => c is not (>= '0' and <= '9') and not (>= 'a' and <= 'f'))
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
