using System.ComponentModel;
using System.Diagnostics;
using System.Globalization;
using System.Text;

namespace AmadeusKit;

public enum SongAnalysisState { Queued, Running, Complete, Failed, Cancelled }
public enum SongPreparationKind { Audio, Instruments, ModelDownload }

public sealed record SongAnalysisItem(string Path, SongAnalysisState State, string? Error = null,
    SongPreparationKind Kind = SongPreparationKind.Audio, SongPreparationProgress? Progress = null,
    bool Untagged = false);

public sealed record SongPreparationProgress(string Stage, int? Percent);

public sealed record SongAnalysisSong(string Path, SongAnalysisState State, IReadOnlyList<SongAnalysisItem> Steps);

internal interface ISongAnalysisJob : IDisposable
{
    Task<string?> Completion { get; }
    event Action<SongPreparationProgress>? Progress;
    void Stop();
}

/// Analyses one song at a time. StopAndWait prevents another job from starting and waits for the current one.
public sealed class SongAnalysisQueue
{
    readonly object _gate = new();
    readonly Func<Workspace, string, SongPreparationKind, ISongAnalysisJob> _start;
    readonly List<SongAnalysisItem> _items = [];
    ISongAnalysisJob? _job;
    bool _stopRequested;

    public SongAnalysisQueue() : this((ws, path, kind) => new SongAnalysisProcess(ws, path, kind)) { }
    internal SongAnalysisQueue(Func<Workspace, string, ISongAnalysisJob> start) : this((ws, path, _) => start(ws, path)) { }
    internal SongAnalysisQueue(Func<Workspace, string, SongPreparationKind, ISongAnalysisJob> start) => _start = start;

    public event Action? Changed;
    public event Action? ProgressChanged;
    public IReadOnlyList<SongAnalysisItem> Items => _items;
    public Workspace? Workspace { get; private set; }
    public bool IsRunning { get; private set; }
    public bool WasStopped { get; private set; }
    public bool StopRequested { get { lock (_gate) return _stopRequested; } }
    public string? StopError { get; private set; }
    public bool CanRetry => !IsRunning && _items.Any(item => item.State is SongAnalysisState.Failed or SongAnalysisState.Cancelled);

    public static IReadOnlyList<SongAnalysisSong> Summarize(IEnumerable<SongAnalysisItem> items) =>
        items.GroupBy(item => item.Path, OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal)
            .Select(group =>
            {
                var steps = group.ToArray();
                var state = steps.Any(step => step.State == SongAnalysisState.Running) ? SongAnalysisState.Running
                    : steps.Any(step => step.State == SongAnalysisState.Queued) ? SongAnalysisState.Queued
                    : steps.Any(step => step.State == SongAnalysisState.Failed) ? SongAnalysisState.Failed
                    : steps.Any(step => step.State == SongAnalysisState.Cancelled) ? SongAnalysisState.Cancelled
                    : SongAnalysisState.Complete;
                return new SongAnalysisSong(group.Key, state, steps);
            }).ToArray();

    public async Task WaitForCompletion()
    {
        var settled = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void ChangedState() { if (!IsRunning) settled.TrySetResult(); }
        Changed += ChangedState;
        try { ChangedState(); await settled.Task; }
        finally { Changed -= ChangedState; }
    }

    public void Start(Workspace workspace, IEnumerable<string> paths, IEnumerable<SongPreparationKind>? kinds = null)
    {
        var files = paths.Distinct(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal).ToList();
        if (files.Count == 0) throw new ArgumentException("Select at least one song.", nameof(paths));
        var steps = (kinds ?? [SongPreparationKind.Audio]).Distinct().ToList();
        if (steps.Count == 0 || steps.Any(kind => kind is not SongPreparationKind.Audio and not SongPreparationKind.Instruments))
            throw new ArgumentException("Select at least one valid preparation step.", nameof(kinds));
        StartItems(workspace, files.SelectMany(path => steps.Select(kind => new SongAnalysisItem(path, SongAnalysisState.Queued, Kind: kind))));
    }

    public void DownloadModel(Workspace workspace) =>
        StartItems(workspace, [new SongAnalysisItem("", SongAnalysisState.Queued, Kind: SongPreparationKind.ModelDownload)]);

    public void RetryUnfinished()
    {
        Workspace workspace;
        lock (_gate)
        {
            if (!CanRetry || Workspace is not { } current)
                throw new InvalidOperationException("There are no unfinished preparation steps to retry.");
            workspace = current;
            for (var i = 0; i < _items.Count; i++)
                if (_items[i].State is SongAnalysisState.Failed or SongAnalysisState.Cancelled)
                    _items[i] = _items[i] with { State = SongAnalysisState.Queued, Error = null, Progress = null };
            _stopRequested = false;
            StopError = null;
            WasStopped = false;
            IsRunning = true;
        }
        Changed?.Invoke();
        _ = Run(workspace);
    }

    void StartItems(Workspace workspace, IEnumerable<SongAnalysisItem> items)
    {
        lock (_gate)
        {
            if (IsRunning) throw new InvalidOperationException("Song preparation is already running.");
            Workspace = workspace;
            _items.Clear();
            _items.AddRange(items);
            _stopRequested = false;
            StopError = null;
            WasStopped = false;
            IsRunning = true;
        }
        Changed?.Invoke();
        _ = Run(workspace);
    }

    async Task Run(Workspace workspace)
    {
        var context = SynchronizationContext.Current;
        for (var index = 0; index < _items.Count; index++)
        {
            ISongAnalysisJob? job = null;
            string? error = null;
            try
            {
                lock (_gate)
                {
                    if (_stopRequested) break;
                    if (_items[index].State != SongAnalysisState.Queued) continue;
                    job = _start(workspace, _items[index].Path, _items[index].Kind);
                    _job = job;
                }
                _items[index] = _items[index] with { State = SongAnalysisState.Running };
                Changed?.Invoke();
                var jobIndex = index;
                var runningJob = job;
                job.Progress += progress =>
                {
                    void Apply()
                    {
                        lock (_gate)
                        {
                            if (!ReferenceEquals(_job, runningJob) || _items[jobIndex].State != SongAnalysisState.Running)
                                return;
                            if (progress.Stage == "untagged")
                            {
                                _items[jobIndex] = _items[jobIndex] with { Untagged = true };
                                return;
                            }
                            if (_items[jobIndex].Progress == progress) return;
                            _items[jobIndex] = _items[jobIndex] with { Progress = progress };
                        }
                        ProgressChanged?.Invoke();
                    }
                    if (context is null) Apply(); else context.Post(_ => Apply(), null);
                };
                error = await job.Completion;
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or Win32Exception
                                      or InvalidOperationException or TimeoutException)
            {
                error = e.Message;
            }
            finally
            {
                lock (_gate)
                {
                    if (ReferenceEquals(_job, job)) _job = null;
                    job?.Dispose();
                }
            }
            lock (_gate)
            {
                _items[index] = _stopRequested
                    ? _items[index] with { State = SongAnalysisState.Cancelled }
                    : error is null
                        ? _items[index] with { State = SongAnalysisState.Complete }
                        : _items[index] with { State = SongAnalysisState.Failed, Error = error };
            }
            Changed?.Invoke();
        }
        lock (_gate)
        {
            WasStopped = _stopRequested;
            for (var i = 0; i < _items.Count; i++)
                if (_items[i].State == SongAnalysisState.Queued)
                    _items[i] = _items[i] with { State = SongAnalysisState.Cancelled };
            IsRunning = false;
            StopError = null;
        }
        Changed?.Invoke();
    }

    /// False means the worker could not be stopped; callers must not start a show until it has exited.
    public bool StopAndWait(bool notify = true)
    {
        var stopped = true;
        lock (_gate)
        {
            if (!IsRunning) return true;
            _stopRequested = true;
            try
            {
                _job?.Stop();
                StopError = null;
            }
            catch (Exception e) when (e is IOException or Win32Exception or InvalidOperationException or TimeoutException)
            {
                StopError = e.Message;
                stopped = false;
            }
        }
        if (notify) Changed?.Invoke();
        return stopped;
    }
}

internal sealed class SongAnalysisProcess : ISongAnalysisJob
{
    readonly Process _process;
    public Task<string?> Completion { get; }
    public event Action<SongPreparationProgress>? Progress;

    public SongAnalysisProcess(Workspace workspace, string path, SongPreparationKind kind)
    {
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add(kind switch
        {
            SongPreparationKind.Audio => "amadeus.audio.prepare_analysis",
            SongPreparationKind.Instruments => "amadeus.audio.prepare_instruments",
            SongPreparationKind.ModelDownload => "amadeus.audio.download_separation_model",
            _ => throw new ArgumentOutOfRangeException(nameof(kind)),
        });
        if (kind != SongPreparationKind.ModelDownload) start.ArgumentList.Add(path);
        foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        _process = Process.Start(start) ?? throw new InvalidOperationException("The song preparation worker did not start.");
        Completion = ReadResult();
    }

    async Task<string?> ReadResult()
    {
        var stderr = _process.StandardError.ReadToEndAsync();
        string? lastOutput = null;
        string? protocolError = null;
        while (await _process.StandardOutput.ReadLineAsync().ConfigureAwait(false) is { } line)
        {
            if (line.StartsWith("AMADEUS_PREPARATION ", StringComparison.Ordinal))
            {
                if (TryProgress(line, out var progress)) Progress?.Invoke(progress!);
                else protocolError = "The preparation worker returned invalid progress.";
            }
            else if (!string.IsNullOrWhiteSpace(line)) lastOutput = line.Trim();
        }
        await _process.WaitForExitAsync().ConfigureAwait(false);
        var error = await stderr.ConfigureAwait(false);
        if (_process.ExitCode == 0) return protocolError;
        var last = error.Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault()?.Trim() ?? lastOutput;
        return string.IsNullOrEmpty(last) ? $"Worker exited with code {_process.ExitCode}." : last;
    }

    internal static bool TryProgress(string line, out SongPreparationProgress? progress)
    {
        progress = null;
        var parts = line.Split(' ');
        if (parts.Length != 3 || parts[0] != "AMADEUS_PREPARATION") return false;
        var numeric = parts[1] is "audio_scan" or "instruments";
        if (!numeric && parts[1] is not ("untagged" or "audio_loading" or "audio_finishing" or "instruments_loading"
            or "instruments_finishing" or "instruments_restart")) return false;
        if (!numeric)
        {
            if (parts[2] != "-") return false;
            progress = new SongPreparationProgress(parts[1], null);
            return true;
        }
        if (!int.TryParse(parts[2], NumberStyles.None, CultureInfo.InvariantCulture, out var percent)
            || percent is < 0 or > 100) return false;
        progress = new SongPreparationProgress(parts[1], percent);
        return true;
    }

    public void Stop()
    {
        if (_process.HasExited) return;
        try { _process.Kill(entireProcessTree: true); }
        catch (InvalidOperationException) when (_process.HasExited) { return; }
        catch (Win32Exception) when (_process.HasExited) { return; }
        if (!_process.WaitForExit(5000)) throw new TimeoutException("The song preparation worker did not stop.");
    }

    public void Dispose() => _process.Dispose();
}
