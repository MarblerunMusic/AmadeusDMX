namespace AmadeusKit.Tests;

public sealed class SongAnalysisQueueTests
{
    sealed class Job : ISongAnalysisJob
    {
        readonly TaskCompletionSource<string?> _completion = new(TaskCreationOptions.RunContinuationsAsynchronously);
        public Task<string?> Completion => _completion.Task;
        public bool Stopped { get; private set; }
        public bool FailStop { get; set; }
        public void Finish(string? error = null) => _completion.TrySetResult(error);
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
        try { Check(); await changed.Task.WaitAsync(TimeSpan.FromSeconds(5)); }
        finally { queue.Changed -= Check; }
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
        Assert.True(queue.StopAndWait());
        Assert.True(jobs[0].Stopped);
        await Until(queue, () => !queue.IsRunning);
        Assert.Single(jobs);
        Assert.True(queue.WasStopped);
        Assert.All(queue.Items, item => Assert.Equal(SongAnalysisState.Cancelled, item.State));
    }

    [Fact]
    public async Task AStopFailureIsReportedAndCanBeRetried()
    {
        using var workspace = new TempWorkspace();
        var job = new Job { FailStop = true };
        var queue = new SongAnalysisQueue((_, _) => job);
        queue.Start(workspace.Ws, ["song.wav"]);
        Assert.False(queue.StopAndWait());
        Assert.Equal("cannot stop", queue.StopError);
        Assert.True(queue.IsRunning);
        job.FailStop = false;
        Assert.True(queue.StopAndWait());
        await Until(queue, () => !queue.IsRunning);
        Assert.Null(queue.StopError);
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
}
