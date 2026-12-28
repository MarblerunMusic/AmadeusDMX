using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace AmadeusKit;

public sealed record SongPreparationStatus(
    [property: JsonPropertyName("path")] string Path,
    [property: JsonPropertyName("analysis")] string Analysis,
    [property: JsonPropertyName("stems")] string Stems,
    [property: JsonPropertyName("error")] string? Error);

public static class SongPreparationStatuses
{
    public static async Task<IReadOnlyList<SongPreparationStatus>> Read(
        Workspace workspace, IReadOnlyDictionary<string, string> environment, IReadOnlyList<string> paths,
        CancellationToken cancellation)
    {
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = true, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = new UTF8Encoding(false), StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("amadeus.audio.preparation_status");
        foreach (var (key, value) in environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        using var process = Process.Start(start) ?? throw new InvalidOperationException("The status reader did not start.");
        using var registration = cancellation.Register(() =>
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (System.ComponentModel.Win32Exception) { }
        });
        var output = process.StandardOutput.ReadToEndAsync(cancellation);
        var error = process.StandardError.ReadToEndAsync(cancellation);
        await process.StandardInput.WriteAsync(JsonSerializer.Serialize(paths).AsMemory(), cancellation);
        process.StandardInput.Close();
        await process.WaitForExitAsync(cancellation);
        var stdout = await output;
        var stderr = await error;
        if (process.ExitCode != 0) throw new InvalidOperationException($"Status reader failed: {stderr.Trim()}");
        return Parse(stdout, paths);
    }

    internal static IReadOnlyList<SongPreparationStatus> Parse(string json, IReadOnlyList<string> paths)
    {
        var results = JsonSerializer.Deserialize<List<SongPreparationStatus>>(json)
            ?? throw new JsonException("The status reader returned no results.");
        if (results.Count != paths.Count || results.Where((result, i) => result.Path != paths[i]).Any()
            || results.Any(r => r.Analysis is not ("cached" or "missing" or "error" or "incomplete" or "stale")
                || r.Stems is not ("cached" or "missing" or "error" or "incomplete")))
            throw new JsonException("The status reader returned invalid results.");
        return results;
    }
}
