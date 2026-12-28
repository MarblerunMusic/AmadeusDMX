using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;

namespace AmadeusKit;

public sealed record SongPreviewSection(
    [property: JsonPropertyName("start")] double Start,
    [property: JsonPropertyName("end")] double End,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("manual")] bool Manual);

public sealed record SongPreviewData(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("duration")] double Duration,
    [property: JsonPropertyName("peaks")] float[] Peaks,
    [property: JsonPropertyName("sections")] SongPreviewSection[] Sections,
    [property: JsonPropertyName("form")] string Form,
    [property: JsonPropertyName("error")] string? Error);

public static class SongPreview
{
    public static async Task<SongPreviewData> Read(Workspace workspace, string path, CancellationToken cancellation)
    {
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("amadeus.audio.song_preview");
        start.ArgumentList.Add(path);
        foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        using var process = Process.Start(start) ?? throw new InvalidOperationException("The song preview did not start.");
        using var registration = cancellation.Register(() =>
        {
            try { if (!process.HasExited) process.Kill(entireProcessTree: true); }
            catch (InvalidOperationException) { }
            catch (Win32Exception) { }
        });
        var output = process.StandardOutput.ReadToEndAsync(cancellation);
        var error = process.StandardError.ReadToEndAsync(cancellation);
        await process.WaitForExitAsync(cancellation);
        var stdout = await output;
        var stderr = await error;
        if (process.ExitCode != 0)
        {
            var message = stderr.Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault()?.Trim();
            throw new InvalidOperationException(message ?? $"Song preview exited with code {process.ExitCode}.");
        }
        return Parse(stdout);
    }

    internal static SongPreviewData Parse(string json)
    {
        var data = JsonSerializer.Deserialize<SongPreviewData>(json) ?? throw new JsonException("Empty song preview.");
        if (string.IsNullOrWhiteSpace(data.Source) || !Path.IsPathFullyQualified(data.Source)
            || !double.IsFinite(data.Duration) || data.Duration <= 0 || data.Peaks is not { Length: > 0 and <= 16384 }
            || data.Peaks.Any(p => !float.IsFinite(p) || p is < 0 or > 1)
            || data.Sections is null || data.Form is not ("missing" or "ready" or "error")
            || data.Sections.Any(s => s is null || !double.IsFinite(s.Start) || !double.IsFinite(s.End)
                || s.Start >= s.End || s.Name is null))
            throw new JsonException("Invalid song preview data.");
        return data;
    }
}
