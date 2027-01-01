using System.ComponentModel;
using System.Text.Json;

namespace AmadeusKit;

public sealed record SongLightingCandidate(string Path, SongPreviewData Preview, SongLightingInfo Info);
public sealed record SongLightingFailure(string Path, string Error);
public sealed record SongLightingInspection(
    IReadOnlyList<SongLightingCandidate> Candidates, IReadOnlyList<SongLightingFailure> Failures, int Duplicates);
public sealed record SongLightingBatchResult(int Completed, IReadOnlyList<SongLightingFailure> Failures, bool Stopped);

public static class SongLightingBatch
{
    public static async Task<SongLightingInspection> Inspect(Workspace workspace, IEnumerable<string> paths,
        SongLightingSelection selection, Action<int, int, string>? progress, CancellationToken cancellation,
        Action<string, string?>? inspected = null)
        => await Inspect(workspace, paths, selection, progress, cancellation, SongPreview.Read, SongLighting.Inspect, inspected);

    internal static async Task<SongLightingInspection> Inspect(Workspace workspace, IEnumerable<string> paths,
        SongLightingSelection selection, Action<int, int, string>? progress, CancellationToken cancellation,
        Func<Workspace, string, CancellationToken, Task<SongPreviewData>> read,
        Func<Workspace, string, SongEditSnapshot, SongLightingSelection, CancellationToken, Task<SongLightingInfo>> inspect,
        Action<string, string?>? inspected = null)
    {
        var files = paths.Distinct(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal).ToArray();
        if (files.Length == 0) throw new ArgumentException("Select at least one song.", nameof(paths));
        var candidates = new List<SongLightingCandidate>();
        var failures = new List<SongLightingFailure>();
        var seen = new HashSet<string>(StringComparer.Ordinal);
        var duplicates = 0;
        for (var index = 0; index < files.Length; index++)
        {
            cancellation.ThrowIfCancellationRequested();
            var path = files[index];
            progress?.Invoke(index + 1, files.Length, path);
            try
            {
                var preview = await read(workspace, path, cancellation);
                if (preview.Form != "ready" || preview.Snapshot is null)
                    throw new InvalidOperationException(preview.Error ?? "The song needs audio analysis before generating lighting.");
                var info = await inspect(workspace, path, preview.Snapshot, selection, cancellation);
                if (!seen.Add(info.SongKey)) duplicates++;
                else candidates.Add(new SongLightingCandidate(path, preview, info));
                inspected?.Invoke(path, null);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or Win32Exception
                                      or InvalidOperationException or JsonException)
            {
                failures.Add(new SongLightingFailure(path, e.Message));
                inspected?.Invoke(path, e.Message);
            }
        }
        return new SongLightingInspection(candidates, failures, duplicates);
    }

    public static async Task<SongLightingBatchResult> Generate(Workspace workspace, SongLightingInspection inspection,
        SongLightingSelection selection, SongLightingSettings settings, Action<int, int, string>? progress,
        CancellationToken cancellation, Action<string>? generated = null, Action<string, string>? failed = null)
        => await Generate(workspace, inspection, selection, settings, progress, cancellation, SongLighting.Generate, generated, failed);

    internal static async Task<SongLightingBatchResult> Generate(Workspace workspace, SongLightingInspection inspection,
        SongLightingSelection selection, SongLightingSettings settings, Action<int, int, string>? progress,
        CancellationToken cancellation,
        Func<Workspace, string, SongEditSnapshot, SongPreviewSection[], SongLightingSelection,
            SongLightingInfo, SongLightingSettings, Task<SongLightingGenerationResult>> generate,
        Action<string>? generated = null, Action<string, string>? failed = null)
    {
        var failures = new List<SongLightingFailure>(inspection.Failures);
        var completed = 0;
        for (var index = 0; index < inspection.Candidates.Count; index++)
        {
            if (cancellation.IsCancellationRequested) return new SongLightingBatchResult(completed, failures, true);
            var candidate = inspection.Candidates[index];
            progress?.Invoke(index + 1, inspection.Candidates.Count, candidate.Path);
            if (cancellation.IsCancellationRequested) return new SongLightingBatchResult(completed, failures, true);
            try
            {
                var snapshot = candidate.Preview.Snapshot ?? throw new InvalidOperationException("The song snapshot is missing.");
                await generate(workspace, candidate.Path, snapshot,
                    candidate.Preview.Sections, selection, candidate.Info, settings);
                completed++;
                generated?.Invoke(candidate.Path);
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or Win32Exception
                                      or InvalidOperationException or JsonException)
            {
                failures.Add(new SongLightingFailure(candidate.Path, e.Message));
                failed?.Invoke(candidate.Path, e.Message);
            }
        }
        return new SongLightingBatchResult(completed, failures, cancellation.IsCancellationRequested);
    }
}
