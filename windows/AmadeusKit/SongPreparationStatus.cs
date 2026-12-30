using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace AmadeusKit;

public sealed record SongPreparationStatus(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("analysis")] string Analysis,
    [property: JsonPropertyName("stems")] string Stems,
    [property: JsonPropertyName("error")] string? Error)
{
    /// "saved", "missing" or "error"; null when no set and rig were asked about.
    [JsonPropertyName("show")] public string? Show { get; init; }
    [JsonPropertyName("timecode")] public string? Timecode { get; init; }
}

public static class SongPreparationStatuses
{
    public static async Task<IReadOnlyList<SongPreparationStatus>> Read(
        Workspace workspace, IReadOnlyDictionary<string, string> environment, IReadOnlyList<string> paths,
        CancellationToken cancellation, SongLightingSelection? selection = null, Action<SongPreparationStatus>? received = null)
    {
        var index = 0;
        void Receive(string line)
        {
            if (index >= paths.Count) throw new JsonException("The status reader returned extra results.");
            var row = Parse("[" + line + "]", [paths[index]])[0];
            index++;
            received?.Invoke(row);
        }
        var chosen = selection is { Rig.Length: > 0, Set.Length: > 0 } ? selection : null;
        return Parse(await ReadWorker(workspace, environment, paths, cancellation, "amadeus.audio.preparation_status",
            new { paths, selection = chosen, stream = received is not null }, received is null ? null : Receive), paths);
    }

    internal static async Task<string> ReadWorker(
        Workspace workspace, IReadOnlyDictionary<string, string> environment, IReadOnlyList<string> paths,
        CancellationToken cancellation, string module, object? request = null, Action<string>? received = null)
    {
        cancellation.ThrowIfCancellationRequested();
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add(module);
        foreach (var (key, value) in environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        using var process = Process.Start(start) ?? throw new InvalidOperationException("The status reader did not start.");
        using var registration = cancellation.Register(() =>
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        });
        var error = process.StandardError.ReadToEndAsync(cancellation);
        try
        {
            await process.StandardInput.WriteAsync(JsonSerializer.Serialize(request ?? paths).AsMemory(), cancellation);
            process.StandardInput.Close();
            string stdout;
            if (received is null)
                stdout = await process.StandardOutput.ReadToEndAsync(cancellation);
            else
            {
                var rows = new List<string>();
                while (await process.StandardOutput.ReadLineAsync(cancellation) is { } line)
                {
                    received(line);
                    rows.Add(line);
                }
                stdout = "[" + string.Join(",", rows) + "]";
            }
            await process.WaitForExitAsync(cancellation);
            var stderr = await error;
            if (process.ExitCode != 0) throw new InvalidOperationException($"Preparation reader failed: {stderr.Trim()}");
            return stdout;
        }
        finally
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        }
    }

    internal static IReadOnlyList<SongPreparationStatus> Parse(string json, IReadOnlyList<string> paths)
    {
        var results = JsonSerializer.Deserialize<List<SongPreparationStatus>>(json)
            ?? throw new JsonException("The status reader returned no results.");
        if (results.Count != paths.Count || results.Where((result, i) => result.Path != paths[i]).Any()
            || results.Any(r => r.Analysis is not ("cached" or "missing" or "error" or "incomplete" or "stale" or "unreadable")
                || r.Stems is not ("cached" or "missing" or "error" or "incomplete" or "stale" or "unreadable")
                || r.Show is not (null or "saved" or "missing" or "error")
                || r.Timecode is not (null or "saved" or "missing" or "error")))
            throw new JsonException("The status reader returned invalid results.");
        return results;
    }
}

public sealed record SongStorageFile(
    [property: JsonPropertyName("path"), JsonRequired] string Path,
    [property: JsonPropertyName("stem_bytes"), JsonRequired] long? StemBytes,
    [property: JsonPropertyName("error"), JsonRequired] string? Error);

public sealed record SongStorageEstimate(
    [property: JsonPropertyName("files"), JsonRequired] IReadOnlyList<SongStorageFile> Files,
    [property: JsonPropertyName("free_bytes"), JsonRequired] long? FreeBytes,
    [property: JsonPropertyName("free_error"), JsonRequired] string? FreeError)
{
    public (decimal Bytes, int Unknown) InstrumentTotals(IReadOnlySet<string>? included = null)
    {
        var files = Files.Where(file => included is null || included.Contains(file.Path)).ToList();
        return (files.Sum(file => (decimal)(file.StemBytes ?? 0)), files.Count(file => file.StemBytes is null));
    }

    public static async Task<SongStorageEstimate> Read(Workspace workspace, IReadOnlyList<string> paths,
        CancellationToken cancellation)
    {
        var json = await SongPreparationStatuses.ReadWorker(workspace, workspace.Environment, paths, cancellation,
            "amadeus.audio.preparation_storage");
        return Parse(json, paths);
    }

    internal static SongStorageEstimate Parse(string json, IReadOnlyList<string> paths)
    {
        var result = JsonSerializer.Deserialize<SongStorageEstimate>(json)
            ?? throw new JsonException("The storage reader returned no results.");
        if (result.Files is null || result.Files.Count != paths.Count
            || result.Files.Where((file, i) => file is null || file.Path != paths[i] || file.StemBytes < 0).Any()
            || result.FreeBytes < 0 || (result.FreeBytes is null && string.IsNullOrWhiteSpace(result.FreeError)))
            throw new JsonException("The storage reader returned invalid results.");
        return result;
    }
}
