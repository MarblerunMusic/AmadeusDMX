using System.Diagnostics;

namespace AmadeusKit.Tests;

public sealed class SongAnalysisQueueTests
{
    sealed class Job : ISongAnalysisJob
    {
        readonly TaskCompletionSource<string?> _completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public Task<string?> Completion => _completion.Task;
        public event Action<SongPreparationProgress>? Progress;
        public bool Stopped { get; private set; }
        public bool FailStop { get; set; }
        public void Finish(string? error = null) => _completion.TrySetResult(error);
        public void Report(string stage, int? percent) => Progress?.Invoke(new(stage, percent));
        public void Stop()
        {
            if (FailStop) throw new InvalidOperationException("cannot stop");
            Stopped = true;
            Finish();
        }
        public void Dispose() { }
    }

    static async Task Until(SongAnalysisQueue queue, Func<bool> condition)
    {
        var changed = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        void Check() { if (condition()) changed.TrySetResult(); }
        queue.Changed += Check;
        queue.ProgressChanged += Check;
        try { Check(); await changed.Task.WaitAsync(TimeSpan.FromSeconds(5)); }
        finally { queue.Changed -= Check; queue.ProgressChanged -= Check; }
    }

    [Fact]
    public async Task ReportsCurrentProgressAndIgnoresUpdatesFromFinishedJobs()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var queue = new SongAnalysisQueue((_, _) => { var job = new Job(); jobs.Add(job); return job; });
        queue.Start(workspace.Ws, ["first.wav", "second.wav"]);
        jobs[0].Report("audio_scan", 42);
        await Until(queue, () => queue.Items[0].Progress?.Percent == 42);
        jobs[0].Finish();
        await Until(queue, () => jobs.Count == 2);
        jobs[0].Report("audio_scan", 90);
        jobs[1].Report("audio_finishing", null);
        await Until(queue, () => queue.Items[1].Progress?.Stage == "audio_finishing");
        Assert.Equal(42, queue.Items[0].Progress?.Percent);
        jobs[1].Finish();
        await Until(queue, () => !queue.IsRunning);
    }

    [Fact]
    public void ValidatesWorkerProgressMessages()
    {
        Assert.True(SongAnalysisProcess.TryProgress("AMADEUS_PREPARATION audio_scan 42", out var progress));
        Assert.Equal(new SongPreparationProgress("audio_scan", 42), progress);
        Assert.True(SongAnalysisProcess.TryProgress("AMADEUS_PREPARATION instruments_finishing -", out _));
        Assert.False(SongAnalysisProcess.TryProgress("AMADEUS_PREPARATION audio_scan 101", out _));
        Assert.False(SongAnalysisProcess.TryProgress("AMADEUS_PREPARATION audio_finishing 50", out _));
        Assert.False(SongAnalysisProcess.TryProgress("AMADEUS_PREPARATION unknown -", out _));
    }

    [Fact]
    public async Task RealWorkerStreamsAudioProgressIntoTheQueue()
    {
        var root = EditorWorkspace.RepoRoot;
        var python = Environment.GetEnvironmentVariable("AMADEUS_TEST_PYTHON") ?? Workspace.VenvPython(root);
        if (!File.Exists(python)) return;
        var temp = Directory.CreateTempSubdirectory("amadeus-progress-test-").FullName;
        try
        {
            var song = Path.Combine(temp, "song.wav");
            var start = new ProcessStartInfo(python)
            {
                WorkingDirectory = root, UseShellExecute = false, RedirectStandardError = true, CreateNoWindow = true,
            };
            start.ArgumentList.Add("-c");
            start.ArgumentList.Add("import sys,numpy as np,soundfile as sf; " +
                "t=np.arange(22050*20)/22050; sf.write(sys.argv[1],0.5*np.sin(2*np.pi*100*t)*np.exp(-((t%0.5)/0.08)),22050)");
            start.ArgumentList.Add(song);
            using var generator = Process.Start(start)!;
            var error = await generator.StandardError.ReadToEndAsync();
            await generator.WaitForExitAsync();
            Assert.True(generator.ExitCode == 0, error);
            var queue = new SongAnalysisQueue();
            var seen = new List<SongPreparationProgress>();
            var finished = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
            queue.ProgressChanged += () => { if (queue.Items[0].Progress is { } p) lock (seen) seen.Add(p); };
            queue.Changed += () => { if (!queue.IsRunning) finished.TrySetResult(); };
            queue.Start(new Workspace(root, temp, python), [song]);
            await finished.Task.WaitAsync(TimeSpan.FromMinutes(3));
            Assert.True(queue.Items[0].State == SongAnalysisState.Complete, queue.Items[0].Error);
            lock (seen)
            {
                Assert.Contains(seen, p => p is { Stage: "audio_scan", Percent: 100 });
                Assert.Contains(seen, p => p.Stage == "audio_finishing");
            }
        }
        finally { Directory.Delete(temp, recursive: true); }
    }

    [Fact]
    public async Task ProcessesOneAtATimeAndContinuesAfterAFailure()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var queue = new SongAnalysisQueue((_, _) => { var job = new Job(); jobs.Add(job); return job; });
        queue.Start(workspace.Ws, ["first.wav", "bad.wav", "last.wav", "first.wav"]);
        Assert.Single(jobs);
        Assert.Equal(3, queue.Items.Count);
        jobs[0].Finish();
        await Until(queue, () => jobs.Count == 2);
        jobs[1].Finish("unreadable");
        await Until(queue, () => jobs.Count == 3);
        jobs[2].Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Equal([SongAnalysisState.Complete, SongAnalysisState.Failed, SongAnalysisState.Complete],
            queue.Items.Select(i => i.State));
        Assert.Equal("unreadable", queue.Items[1].Error);
    }

    [Fact]
    public async Task StoppingWaitsForTheCurrentJobAndDoesNotStartTheNext()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var queue = new SongAnalysisQueue((_, _) => { var job = new Job(); jobs.Add(job); return job; });
        queue.Start(workspace.Ws, ["first.wav", "next.wav"]);
        var settled = queue.WaitForCompletion();
        Assert.False(settled.IsCompleted);
        Assert.True(queue.StopAndWait());
        Assert.True(jobs[0].Stopped);
        await Until(queue, () => !queue.IsRunning);
        Assert.Single(jobs);
        Assert.True(queue.WasStopped);
        Assert.All(queue.Items, item => Assert.Equal(SongAnalysisState.Cancelled, item.State));
        await settled.WaitAsync(TimeSpan.FromSeconds(5));
    }

    [Fact]
    public async Task AStopFailureIsReportedAndCanBeRetried()
    {
        using var workspace = new TempWorkspace();
        var job = new Job { FailStop = true };
        var queue = new SongAnalysisQueue((_, _) => job);
        queue.Start(workspace.Ws, ["song.wav"]);
        var settled = queue.WaitForCompletion();
        Assert.False(queue.StopAndWait());
        Assert.Equal("cannot stop", queue.StopError);
        Assert.True(queue.IsRunning);
        Assert.False(settled.IsCompleted);
        job.FailStop = false;
        Assert.True(queue.StopAndWait());
        await Until(queue, () => !queue.IsRunning);
        Assert.Null(queue.StopError);
        await settled.WaitAsync(TimeSpan.FromSeconds(5));
    }

    [Fact]
    public void SongSummaryDoesNotCheckOffAnUnfinishedInstrumentStep()
    {
        var progress = new SongPreparationProgress("instruments", 37);
        SongAnalysisItem[] items =
        [
            new("song.wav", SongAnalysisState.Failed, "audio error"),
            new("song.wav", SongAnalysisState.Running, Kind: SongPreparationKind.Instruments, Progress: progress),
        ];
        var song = Assert.Single(SongAnalysisQueue.Summarize(items));
        Assert.Equal(SongAnalysisState.Running, song.State);
        Assert.Equal("audio error", song.Steps[0].Error);
        Assert.Equal(progress, song.Steps[1].Progress);
        Assert.Equal(SongAnalysisState.Queued, Assert.Single(SongAnalysisQueue.Summarize(
            [items[0] with { State = SongAnalysisState.Complete }, items[1] with { State = SongAnalysisState.Queued }])).State);
    }

    [Fact]
    public void SongSummaryRetainsCompletedWorkAndFailuresAfterCancellation()
    {
        SongAnalysisItem[] items =
        [
            new("done.wav", SongAnalysisState.Complete),
            new("bad.wav", SongAnalysisState.Failed, "model unavailable", SongPreparationKind.Instruments),
            new("done.wav", SongAnalysisState.Complete, Kind: SongPreparationKind.Instruments),
            new("bad.wav", SongAnalysisState.Cancelled),
            new("partial.wav", SongAnalysisState.Complete),
            new("partial.wav", SongAnalysisState.Cancelled, Kind: SongPreparationKind.Instruments),
        ];
        var songs = SongAnalysisQueue.Summarize(items);
        Assert.Equal(["done.wav", "bad.wav", "partial.wav"], songs.Select(song => song.Path));
        Assert.Equal([SongAnalysisState.Complete, SongAnalysisState.Failed, SongAnalysisState.Cancelled],
            songs.Select(song => song.State));
        Assert.Equal("model unavailable", songs[1].Steps[0].Error);
        Assert.Equal(SongAnalysisState.Complete, songs[2].Steps[0].State);
    }

    [Fact]
    public async Task AWorkerStartFailureDoesNotPreventTheRestOrARetry()
    {
        using var workspace = new TempWorkspace();
        var job = new Job();
        var starts = 0;
        var queue = new SongAnalysisQueue((_, _) =>
        {
            if (starts++ == 0) throw new IOException("worker unavailable");
            return job;
        });
        queue.Start(workspace.Ws, ["first.wav", "second.wav"]);
        Assert.Equal(SongAnalysisState.Failed, queue.Items[0].State);
        Assert.Equal("worker unavailable", queue.Items[0].Error);
        job.Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Equal(SongAnalysisState.Complete, queue.Items[1].State);

        job = new Job();
        queue.Start(workspace.Ws, ["first.wav"]);
        job.Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Single(queue.Items);
        Assert.Equal(SongAnalysisState.Complete, queue.Items[0].State);
        Assert.False(queue.WasStopped);
    }

    [Fact]
    public async Task PreparesBothStepsPerSongAndPreservesIndividualFailures()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var started = new List<(string, SongPreparationKind)>();
        var queue = new SongAnalysisQueue((_, path, kind) =>
        {
            started.Add((path, kind));
            var job = new Job();
            jobs.Add(job);
            return job;
        });
        queue.Start(workspace.Ws, ["first.wav", "second.wav"],
            [SongPreparationKind.Audio, SongPreparationKind.Instruments]);
        jobs[0].Finish();
        await Until(queue, () => jobs.Count == 2);
        jobs[1].Finish("model missing");
        await Until(queue, () => jobs.Count == 3);
        jobs[2].Finish();
        await Until(queue, () => jobs.Count == 4);
        jobs[3].Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Equal([
            ("first.wav", SongPreparationKind.Audio), ("first.wav", SongPreparationKind.Instruments),
            ("second.wav", SongPreparationKind.Audio), ("second.wav", SongPreparationKind.Instruments),
        ], started);
        Assert.Equal(SongAnalysisState.Failed, queue.Items[1].State);
        Assert.Equal("model missing", queue.Items[1].Error);
        Assert.Equal(SongAnalysisState.Complete, queue.Items[3].State);
    }

    [Fact]
    public async Task StoppingInstrumentPreparationDoesNotStartLaterSteps()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var queue = new SongAnalysisQueue((_, _, _) => { var job = new Job(); jobs.Add(job); return job; });
        queue.Start(workspace.Ws, ["first.wav", "second.wav"],
            [SongPreparationKind.Audio, SongPreparationKind.Instruments]);
        jobs[0].Finish();
        await Until(queue, () => jobs.Count == 2);
        Assert.True(queue.StopAndWait());
        await Until(queue, () => !queue.IsRunning);
        Assert.True(jobs[1].Stopped);
        Assert.Equal([SongAnalysisState.Complete, SongAnalysisState.Cancelled,
            SongAnalysisState.Cancelled, SongAnalysisState.Cancelled], queue.Items.Select(i => i.State));
    }

    [Fact]
    public async Task RetryRunsOnlyFailedAndStoppedStepsWithoutRepeatingCompletedWork()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var started = new List<(string, SongPreparationKind)>();
        var queue = new SongAnalysisQueue((_, path, kind) =>
        {
            started.Add((path, kind));
            var job = new Job();
            jobs.Add(job);
            return job;
        });
        queue.Start(workspace.Ws, ["first.wav", "second.wav"],
            [SongPreparationKind.Audio, SongPreparationKind.Instruments]);
        jobs[0].Finish();
        await Until(queue, () => jobs.Count == 2);
        jobs[1].Report("instruments", 30);
        jobs[1].Finish("model missing");
        await Until(queue, () => jobs.Count == 3);
        jobs[2].Finish();
        await Until(queue, () => jobs.Count == 4);
        Assert.True(queue.StopAndWait());
        await Until(queue, () => !queue.IsRunning);
        Assert.True(queue.CanRetry);

        queue.RetryUnfinished();
        Assert.False(queue.CanRetry);
        Assert.False(queue.WasStopped);
        Assert.False(queue.StopRequested);
        Assert.Equal(("first.wav", SongPreparationKind.Instruments), started[4]);
        Assert.Null(queue.Items[1].Error);
        Assert.Null(queue.Items[1].Progress);
        jobs[4].Finish();
        await Until(queue, () => jobs.Count == 6);
        Assert.Equal(("second.wav", SongPreparationKind.Instruments), started[5]);
        jobs[5].Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.All(queue.Items, item => Assert.Equal(SongAnalysisState.Complete, item.State));
        Assert.False(queue.CanRetry);
        Assert.Equal(6, started.Count);
    }

    [Fact]
    public async Task RetryRequiresAnUnfinishedIdleQueue()
    {
        using var workspace = new TempWorkspace();
        var job = new Job();
        var queue = new SongAnalysisQueue((_, _) => job);
        Assert.Throws<InvalidOperationException>(queue.RetryUnfinished);
        queue.Start(workspace.Ws, ["song.wav"]);
        Assert.Throws<InvalidOperationException>(queue.RetryUnfinished);
        job.Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Throws<InvalidOperationException>(queue.RetryUnfinished);
    }

    [Fact]
    public async Task ModelDownloadUsesTheSameCancelableQueue()
    {
        using var workspace = new TempWorkspace();
        var job = new Job();
        SongPreparationKind? started = null;
        var queue = new SongAnalysisQueue((_, _, kind) => { started = kind; return job; });
        queue.DownloadModel(workspace.Ws);
        Assert.Equal(SongPreparationKind.ModelDownload, started);
        Assert.True(queue.StopAndWait());
        await Until(queue, () => !queue.IsRunning);
        Assert.True(job.Stopped);
        Assert.Equal(SongAnalysisState.Cancelled, Assert.Single(queue.Items).State);
    }

    [Fact]
    public async Task FailedModelDownloadCanBeRetriedExplicitly()
    {
        using var workspace = new TempWorkspace();
        var jobs = new List<Job>();
        var kinds = new List<SongPreparationKind>();
        var queue = new SongAnalysisQueue((_, _, kind) =>
        {
            kinds.Add(kind);
            var job = new Job();
            jobs.Add(job);
            return job;
        });
        queue.DownloadModel(workspace.Ws);
        jobs[0].Finish("offline");
        await Until(queue, () => !queue.IsRunning);
        Assert.True(queue.CanRetry);
        queue.RetryUnfinished();
        jobs[1].Finish();
        await Until(queue, () => !queue.IsRunning);
        Assert.Equal([SongPreparationKind.ModelDownload, SongPreparationKind.ModelDownload], kinds);
        Assert.Equal(SongAnalysisState.Complete, Assert.Single(queue.Items).State);
    }
}
