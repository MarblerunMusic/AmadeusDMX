using System.ComponentModel;
using System.Diagnostics;
using System.Text;
using System.Text.Json;
using System.Text.Json.Serialization;
using static AmadeusKit.Strings;

namespace AmadeusKit;

public sealed record SongPreviewSection(
    [property: JsonPropertyName("start")] double Start,
    [property: JsonPropertyName("end")] double End,
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("manual")] bool Manual,
    [property: JsonPropertyName("label")] string? Label = null);

public sealed record SongEditInterval(
    [property: JsonPropertyName("start")] double Start,
    [property: JsonPropertyName("end")] double End,
    [property: JsonPropertyName("name")] string Name);

public sealed record SongDisplayLabel(
    [property: JsonPropertyName("start")] double Start,
    [property: JsonPropertyName("end")] double End,
    [property: JsonPropertyName("text")] string Text);

public sealed record SongSpecialMoment(
    [property: JsonPropertyName("id")] string Id,
    [property: JsonPropertyName("kind")] string Kind,
    [property: JsonPropertyName("time")] double Time,
    [property: JsonPropertyName("duration")] double Duration,
    [property: JsonPropertyName("release")] double? Release = null,
    [property: JsonPropertyName("lead_start")] double? LeadStart = null,
    [property: JsonPropertyName("lead_level")] double? LeadLevel = null);

public sealed record SongSavedEdits(
    [property: JsonPropertyName("duration")] double Duration,
    [property: JsonPropertyName("sections")] SongEditInterval[] Sections,
    [property: JsonPropertyName("labels")] SongDisplayLabel[]? Labels = null);

public sealed record SongLoadedEdits(
    [property: JsonPropertyName("edits")] SongSavedEdits Edits,
    [property: JsonPropertyName("scope")] string Scope);

public sealed record SongEditSnapshot(
    [property: JsonPropertyName("content")] string Content,
    [property: JsonPropertyName("location")] string Location,
    [property: JsonPropertyName("duration")] double Duration,
    [property: JsonPropertyName("saved")] SongLoadedEdits? Saved);

public sealed record SongPreviewData(
    [property: JsonPropertyName("source")] string Source,
    [property: JsonPropertyName("duration")] double Duration,
    [property: JsonPropertyName("peaks")] float[] Peaks,
    [property: JsonPropertyName("sections")] SongPreviewSection[] Sections,
    [property: JsonPropertyName("automatic")] SongPreviewSection[] Automatic,
    [property: JsonPropertyName("beats")] double[] Beats,
    [property: JsonPropertyName("bars")] int[] Bars,
    [property: JsonPropertyName("form")] string Form,
    [property: JsonPropertyName("error")] string? Error,
    [property: JsonPropertyName("snapshot")] SongEditSnapshot? Snapshot,
    [property: JsonPropertyName("grid_status")] string GridStatus = "missing",
    [property: JsonPropertyName("moments")] SongSpecialMoment[]? Moments = null,
    [property: JsonPropertyName("moment_revision")] string MomentRevision = "",
    [property: JsonPropertyName("moment_error")] string? MomentError = null);

public enum SongSectionOperation { Split, Move, Merge }

public sealed record SongEditResult(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("sections")] SongPreviewSection[] Sections,
    [property: JsonPropertyName("saved")] SongLoadedEdits Saved);

public sealed record SongScopeResult(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("sections")] SongPreviewSection[] Sections,
    [property: JsonPropertyName("saved")] SongLoadedEdits? Saved,
    [property: JsonPropertyName("content")] string? Content = null,
    [property: JsonPropertyName("moments")] SongSpecialMoment[]? Moments = null,
    [property: JsonPropertyName("moment_revision")] string MomentRevision = "");

public sealed record SongMomentResult(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("moments")] SongSpecialMoment[] Moments,
    [property: JsonPropertyName("moment_revision")] string MomentRevision);

public sealed record SongRecoveryCandidate(
    [property: JsonPropertyName("location")] string Location,
    [property: JsonPropertyName("edits")] SongSavedEdits Edits)
{
    [JsonPropertyName("lighting_revisions")] public Dictionary<string, string> LightingRevisions { get; init; } = [];
    [JsonPropertyName("lighting_error")] public string? LightingError { get; init; }
}

public sealed record SongRecoveryCandidates(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("candidates")] SongRecoveryCandidate[] Candidates,
    [property: JsonPropertyName("unreadable")] int Unreadable);

public sealed class SongTimelineFollow
{
    public bool Enabled { get; private set; } = true;
    public bool AtEnd { get; private set; }

    public void SetEnabled(bool enabled) => Enabled = enabled;
    public void PlaybackEnded() => AtEnd = true;
    public void PlaybackStarted() => AtEnd = false;
    public void Seeked() => AtEnd = false;

    public double? Offset(double position, double contentWidth, double viewportWidth, bool playing, bool requested = false)
    {
        if (!Enabled || AtEnd || !playing && !requested) return null;
        return Math.Clamp(position * contentWidth - viewportWidth * 0.2, 0, Math.Max(0, contentWidth - viewportWidth));
    }
}

public static class SongPreview
{
    public static string PlaybackErrorDetails(string? message, string fallback, int? hresult)
    {
        var details = hresult == unchecked((int)0xC00D4E85)
            ? L("Another application has exclusive control of the audio output. Use shared audio in your DJ software or close the other application, then reopen this song.")
            : string.IsNullOrWhiteSpace(message) ? fallback : message;
        return hresult is { } code ? $"{details} (0x{code:X8})" : details;
    }

    public static async Task<SongPreviewData> Read(Workspace workspace, string path, CancellationToken cancellation)
        => Parse(await Run(workspace, path, "amadeus.audio.song_preview", null, cancellation));

    public static async Task ChangeSection(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection selected, string? name, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { snapshot, selected, name });
        await Write(workspace, path, request, cancellation);
    }

    public static async Task ChangeBoundary(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection selected, SongSectionOperation operation, double? position,
        SongPreviewSection? following, CancellationToken cancellation)
    {
        var action = operation switch
        {
            SongSectionOperation.Split => "split",
            SongSectionOperation.Move => "move",
            SongSectionOperation.Merge => "merge",
            _ => throw new ArgumentOutOfRangeException(nameof(operation)),
        };
        var request = JsonSerializer.Serialize(new { snapshot, selected, action, position, following });
        await Write(workspace, path, request, cancellation);
    }

    public static async Task<SongEditResult> Replace(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] expectedRows, SongEditInterval[] sections, SongDisplayLabel[] labels, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { snapshot, expected_rows = expectedRows, sections, labels });
        var json = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        var result = JsonSerializer.Deserialize<SongEditResult>(json) ?? throw new JsonException("Empty section response.");
        if (!result.Ok || result.Sections is null || result.Saved is null
            || result.Sections.Any(s => s is null || !double.IsFinite(s.Start) || !double.IsFinite(s.End)
                || s.Start >= s.End || s.Name is null || s.Label is { Length: > 200 })
            || !ValidSnapshot(snapshot with { Saved = result.Saved }))
            throw new JsonException("Invalid section change response.");
        return result;
    }

    public static async Task<SongMomentResult> ReplaceMoments(Workspace workspace, string path,
        SongEditSnapshot snapshot, string revision, SongSpecialMoment[] moments, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { snapshot, revision, moments });
        var json = await Run(workspace, path, "amadeus.audio.song_moments", request, cancellation);
        var result = JsonSerializer.Deserialize<SongMomentResult>(json)
            ?? throw new JsonException("Empty special-moment response.");
        if (!result.Ok || string.IsNullOrWhiteSpace(result.MomentRevision) || result.Moments is null
            || result.Moments.Length > SpecialMomentEditor.MaximumMoments
            || result.Moments.Any(moment => moment is null || !Guid.TryParse(moment.Id, out _)
                || !SpecialMomentEditor.Kinds.Contains(moment.Kind) || !double.IsFinite(moment.Time)
                || !double.IsFinite(moment.Duration) || moment.Time < 0 || moment.Duration < 0
                || !ValidMomentLead(moment)
                || moment.Kind == "prechorus_drop" && (moment.Release is not double release || !double.IsFinite(release)
                    || moment.Time + moment.Duration > release + 0.001 || release > snapshot.Duration)))
            throw new JsonException("Invalid special-moment response.");
        return result;
    }

    public static async Task<SongScopeResult> ChangeScope(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] expectedRows, string scope, CancellationToken cancellation)
    {
        if (scope is not ("copy" or "shared")) throw new ArgumentOutOfRangeException(nameof(scope));
        var request = JsonSerializer.Serialize(new { snapshot, expected_rows = expectedRows, scope });
        var json = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        return ParseScopeResult(json, snapshot, scope);
    }

    public static async Task<SongRecoveryCandidates> FindRecoveryCandidates(Workspace workspace, string path,
        SongEditSnapshot snapshot, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { snapshot, recovery = "list" });
        var json = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        var result = JsonSerializer.Deserialize<SongRecoveryCandidates>(json)
            ?? throw new JsonException("Empty recovery response.");
        if (!result.Ok || result.Unreadable < 0 || result.Candidates is null || result.Candidates.Any(candidate =>
            candidate is null || string.IsNullOrWhiteSpace(candidate.Location) || !Path.IsPathFullyQualified(candidate.Location)
            || candidate.LightingRevisions is null || candidate.LightingRevisions.Any(item =>
                string.IsNullOrWhiteSpace(item.Key) || string.IsNullOrWhiteSpace(item.Value))
            || !ValidSnapshot(snapshot with { Saved = new SongLoadedEdits(candidate.Edits, "copy") })))
            throw new JsonException("Invalid recovery response.");
        return result;
    }

    public static async Task<SongScopeResult> RecoverCopy(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] expectedRows, SongRecoveryCandidate candidate, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new
        {
            snapshot, expected_rows = expectedRows, candidate = new { location = candidate.Location, edits = candidate.Edits },
        });
        var json = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        return ParseScopeResult(json, snapshot, "copy");
    }

    static SongScopeResult ParseScopeResult(string json, SongEditSnapshot snapshot, string scope)
    {
        var result = JsonSerializer.Deserialize<SongScopeResult>(json) ?? throw new JsonException("Empty scope response.");
        if (!result.Ok || result.Sections is null
            || result.Sections.Any(s => s is null || !double.IsFinite(s.Start) || !double.IsFinite(s.End)
                || s.Start >= s.End || s.Name is null || s.Label is { Length: > 200 })
            || !ValidSnapshot(snapshot with { Content = result.Content ?? snapshot.Content, Saved = result.Saved })
            || (result.Saved?.Scope ?? "shared") != scope
            || result.Moments is null
            || result.Moments.Length > SpecialMomentEditor.MaximumMoments
            || result.Moments.Any(moment => moment is null || !Guid.TryParse(moment.Id, out _)
                || !SpecialMomentEditor.Kinds.Contains(moment.Kind) || !double.IsFinite(moment.Time)
                || !double.IsFinite(moment.Duration) || moment.Time < 0 || moment.Duration < 0
                || !ValidMomentLead(moment)
                || moment.Kind == "prechorus_drop" && (moment.Release is not double release || !double.IsFinite(release)
                    || moment.Time + moment.Duration > release + 0.001 || release > snapshot.Duration)))
            throw new JsonException("Invalid section scope response.");
        return result;
    }

    public static async Task<string[]> Reanalyse(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] selected, CancellationToken cancellation)
        => await ReanalyseRequest(workspace, path, selected, new { snapshot, selected, analyse = true }, cancellation);

    public static async Task<string[]> Reanalyse(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] selected, SongPreviewSection[] expectedRows, SongEditInterval[] sections,
        SongDisplayLabel[] labels, CancellationToken cancellation)
        => await ReanalyseRequest(workspace, path, selected,
            new { snapshot, selected, analyse = true, expected_rows = expectedRows, sections, labels }, cancellation);

    static async Task<string[]> ReanalyseRequest(Workspace workspace, string path, SongPreviewSection[] selected,
        object input, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(input);
        var json = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("names", out var names) || names.ValueKind != JsonValueKind.Array)
            throw new JsonException("Invalid section analysis response.");
        var result = names.EnumerateArray().Select(value => value.GetString() ?? "").ToArray();
        if (result.Length != selected.Length || result.Any(string.IsNullOrEmpty))
            throw new JsonException("Invalid section analysis response.");
        return result;
    }

    static async Task Write(Workspace workspace, string path, string request, CancellationToken cancellation)
    {
        var result = await Run(workspace, path, "amadeus.audio.song_section_edit", request, cancellation);
        using var document = JsonDocument.Parse(result);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True)
            throw new JsonException("Invalid section change response.");
    }

    internal static async Task<string> Run(Workspace workspace, string path, string module, string? input,
        CancellationToken cancellation, IReadOnlyDictionary<string, string>? environment = null)
    {
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardInput = input is not null, RedirectStandardOutput = true, RedirectStandardError = true,
            StandardInputEncoding = input is null ? null : new UTF8Encoding(false),
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add(module);
        start.ArgumentList.Add(path);
        foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
        foreach (var (key, value) in environment ?? new Dictionary<string, string>()) start.Environment[key] = value;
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
        if (input is not null)
        {
            await process.StandardInput.WriteAsync(input.AsMemory(), cancellation);
            process.StandardInput.Close();
        }
        await process.WaitForExitAsync(cancellation);
        var stdout = await output;
        var stderr = await error;
        if (process.ExitCode != 0)
        {
            var message = stderr.Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault()?.Trim();
            throw new InvalidOperationException(message ?? $"Song preview exited with code {process.ExitCode}.");
        }
        return stdout;
    }

    internal static SongPreviewData Parse(string json)
    {
        var data = JsonSerializer.Deserialize<SongPreviewData>(json) ?? throw new JsonException("Empty song preview.");
        if (string.IsNullOrWhiteSpace(data.Source) || !Path.IsPathFullyQualified(data.Source)
            || !double.IsFinite(data.Duration) || data.Duration <= 0 || data.Peaks is not { Length: > 0 and <= 16384 }
            || data.Peaks.Any(p => !float.IsFinite(p) || p is < 0 or > 1)
            || data.Sections is null || data.Automatic is null || data.Beats is null || data.Bars is null
            || data.Beats.Any(b => !double.IsFinite(b) || b < 0 || b > data.Duration + 0.1)
            || data.Beats.Zip(data.Beats.Skip(1), (a, b) => a >= b).Any(invalid => invalid)
            || data.Bars.Any(b => b < 0 || b >= data.Beats.Length)
            || data.Bars.Zip(data.Bars.Skip(1), (a, b) => a >= b).Any(invalid => invalid)
            || data.Form is not ("missing" or "ready" or "error")
            || data.GridStatus is not ("virtualdj" or "virtualdj_fluid" or "missing" or "unsupported" or "stale" or "invalid" or "ambiguous" or "error"
                or "mixxx" or "mixxx_missing" or "mixxx_unsupported" or "mixxx_stale" or "mixxx_invalid" or "mixxx_ambiguous" or "mixxx_error" or "djay")
            || data.Form == "ready" && !ValidSnapshot(data.Snapshot)
            || data.Moments is { Length: > SpecialMomentEditor.MaximumMoments }
            || data.Moments is not null && data.Moments.Any(moment => moment is null
                || !Guid.TryParse(moment.Id, out _) || !SpecialMomentEditor.Kinds.Contains(moment.Kind)
                || !double.IsFinite(moment.Time) || !double.IsFinite(moment.Duration)
                || moment.Time < 0 || moment.Duration < 0
                || !ValidMomentLead(moment)
                || moment.Kind == "prechorus_drop" && (moment.Release is not double release || !double.IsFinite(release)
                    || moment.Time + moment.Duration > release + 0.001 || release > data.Duration))
            || data.MomentRevision is null
            || data.Sections.Concat(data.Automatic).Any(s => s is null || !double.IsFinite(s.Start) || !double.IsFinite(s.End)
                || s.Start >= s.End || s.Name is null || s.Label is { Length: > 200 }))
            throw new JsonException("Invalid song preview data.");
        return data;
    }

    static bool ValidMomentLead(SongSpecialMoment moment) =>
        moment.Kind == "hit"
            ? (moment.LeadStart is not double start || double.IsFinite(start) && start >= 0 && start <= moment.Time)
                && (moment.LeadLevel is not double level || double.IsFinite(level) && level >= 0 && level <= 1)
            : moment.LeadStart is null && moment.LeadLevel is null;

    static bool ValidSnapshot(SongEditSnapshot? snapshot)
    {
        static bool Digest(string? value) => value is { Length: 64 }
            && value.All(c => c is >= '0' and <= '9' or >= 'a' and <= 'f');
        if (snapshot is null || !Digest(snapshot.Content) || !Digest(snapshot.Location)
            || !double.IsFinite(snapshot.Duration) || snapshot.Duration <= 0) return false;
        if (snapshot.Saved is not { } saved) return true;
        return saved.Scope is "shared" or "copy" && saved.Edits is { } edits
            && double.IsFinite(edits.Duration) && edits.Duration > 0 && edits.Sections is not null
            && edits.Sections.All(s => s is not null && double.IsFinite(s.Start) && double.IsFinite(s.End)
                && s.Start >= 0 && s.Start < s.End && s.End <= edits.Duration && s.Name is { Length: > 0 })
            && (edits.Labels is null || edits.Labels.All(s => s is not null && double.IsFinite(s.Start)
                && double.IsFinite(s.End) && s.Start >= 0 && s.Start < s.End && s.End <= edits.Duration
                && !string.IsNullOrWhiteSpace(s.Text) && s.Text.Length <= 200));
    }
}
