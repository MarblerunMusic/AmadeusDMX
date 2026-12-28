using System.ComponentModel;
using System.Diagnostics;
using System.Text;

namespace AmadeusKit;

public enum SongAnalysisState { Queued, Running, Complete, Failed, Cancelled }

public sealed record SongAnalysisItem(string Path, SongAnalysisState State, string? Error = null);

internal interface ISongAnalysisJob : IDisposable
{
    Task<string?> Completion { get; }
    void Stop();
}

/// Analyses one song at a time. StopAndWait prevents another job from starting and waits for the current one.
public sealed class SongAnalysisQueue
{
    readonly object _gate = new();
    readonly Func<Workspace, string, ISongAnalysisJob> _start;
    readonly List<SongAnalysisItem> _items = [];
    ISongAnalysisJob? _job;
    bool _stopRequested;

    public SongAnalysisQueue() : this((ws, path) => new SongAnalysisProcess(ws, path)) { }
    internal SongAnalysisQueue(Func<Workspace, string, ISongAnalysisJob> start) => _start = start;

    public event Action? Changed;
    public IReadOnlyList<SongAnalysisItem> Items => _items;
    public Workspace? Workspace { get; private set; }
    public bool IsRunning { get; private set; }
    public bool WasStopped { get; private set; }
    public bool StopRequested { get { lock (_gate) return _stopRequested; } }
    public string? StopError { get; private set; }

    public void Start(Workspace workspace, IEnumerable<string> paths)
    {
        var files = paths.Distinct(OperatingSystem.IsWindows() ? StringComparer.OrdinalIgnoreCase : StringComparer.Ordinal).ToList();
        if (files.Count == 0) throw new ArgumentException("Select at least one song.", nameof(paths));
        lock (_gate)
        {
            if (IsRunning) throw new InvalidOperationException("Audio analysis is already running.");
            Workspace = workspace;
            _items.Clear();
            _items.AddRange(files.Select(path => new SongAnalysisItem(path, SongAnalysisState.Queued)));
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
        for (var index = 0; index < _items.Count; index++)
        {
            ISongAnalysisJob? job = null;
            string? error = null;
            try
            {
                lock (_gate)
                {
                    if (_stopRequested) break;
                    job = _start(workspace, _items[index].Path);
                    _job = job;
                }
                _items[index] = _items[index] with { State = SongAnalysisState.Running };
                Changed?.Invoke();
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

    public SongAnalysisProcess(Workspace workspace, string path)
    {
        var start = new ProcessStartInfo(workspace.Python)
        {
            WorkingDirectory = workspace.Root, UseShellExecute = false, CreateNoWindow = true,
            RedirectStandardOutput = true, RedirectStandardError = true,
            StandardOutputEncoding = Encoding.UTF8, StandardErrorEncoding = Encoding.UTF8,
        };
        start.ArgumentList.Add("-B");
        start.ArgumentList.Add("-m");
        start.ArgumentList.Add("amadeus.audio.prepare_analysis");
        start.ArgumentList.Add(path);
        foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
        start.Environment["PYTHONIOENCODING"] = "utf-8";
        _process = Process.Start(start) ?? throw new InvalidOperationException("The audio analysis worker did not start.");
        Completion = ReadResult();
    }

    async Task<string?> ReadResult()
    {
        var stdout = _process.StandardOutput.ReadToEndAsync();
        var stderr = _process.StandardError.ReadToEndAsync();
        await _process.WaitForExitAsync().ConfigureAwait(false);
        var output = await stdout.ConfigureAwait(false);
        var error = await stderr.ConfigureAwait(false);
        if (_process.ExitCode == 0) return null;
        var last = (error.Length > 0 ? error : output).Split('\n', StringSplitOptions.RemoveEmptyEntries).LastOrDefault()?.Trim();
        return string.IsNullOrEmpty(last) ? $"Worker exited with code {_process.ExitCode}." : last;
    }

    public void Stop()
    {
        if (_process.HasExited) return;
        try { _process.Kill(entireProcessTree: true); }
        catch (InvalidOperationException) when (_process.HasExited) { return; }
        catch (Win32Exception) when (_process.HasExited) { return; }
        if (!_process.WaitForExit(5000)) throw new TimeoutException("The audio analysis worker did not stop.");
    }

    public void Dispose() => _process.Dispose();
}
