using System.ComponentModel;
using System.Text.Json;

namespace AmadeusDMX;

sealed class SongPreparationDialog
{
    sealed class Row(TextBlock text)
    {
        public TextBlock Text { get; } = text;
        public SongAnalysisState State { get; set; } = SongAnalysisState.Queued;
    }
    readonly Dictionary<string, Row> _rows = new(StringComparer.OrdinalIgnoreCase);
    readonly TextBlock _message = UI.Text("", Font.Callout).Wrap();
    readonly ProgressBar _progress = new() { Minimum = 0, Maximum = 100, IsIndeterminate = true };
    readonly ContentDialog _dialog;
    readonly Action _cancel;
    readonly bool _betweenSongs;
    readonly bool _autoCloseSuccess;
    bool _finished, _cancelRequested;
    string? _current;

    public SongPreparationDialog(XamlRoot root, string title, IEnumerable<string> paths, Action cancel,
        bool betweenSongs = false, bool autoCloseSuccess = false)
    {
        _cancel = cancel;
        _betweenSongs = betweenSongs;
        _autoCloseSuccess = autoCloseSuccess;
        var list = UI.VStack(8);
        foreach (var path in paths.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            var text = UI.Text("", Font.Callout).Wrap().Tooltip(path);
            _rows.Add(path, new(text));
            Set(path, SongAnalysisState.Queued, "");
            list.Children.Add(text);
        }
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetLiveSetting(_message,
            Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_progress, L("Current song progress"));
        _dialog = new ContentDialog
        {
            XamlRoot = root, Title = title,
            Content = UI.VStack(10, _message, _progress,
                new ScrollViewer { Content = list, MaxHeight = 360 },
                UI.Text(betweenSongs
                    ? L("Cancel stops before the next song. A song already generating finishes first.")
                    : L("Cancel stops the current preparation worker and leaves completed work intact."), Font.Caption).Secondary().Wrap()),
            PrimaryButtonText = L("Done"), CloseButtonText = L("Cancel"),
            IsPrimaryButtonEnabled = false, DefaultButton = ContentDialogButton.None,
        };
        _dialog.Closing += (_, args) =>
        {
            if (_finished) return;
            args.Cancel = true;
            if (_cancelRequested) return;
            try
            {
                _cancel();
                _cancelRequested = true;
                _message.Text = _betweenSongs
                    ? L("Stopping after the current song…") : L("Stopping song preparation…");
            }
            catch (Exception error) when (error is IOException or Win32Exception or InvalidOperationException or TimeoutException)
            {
                _message.Text = L("Could not stop preparation: {0}. Try Cancel again.", error.Message);
            }
        };
    }

    public void Start(string path, string stage)
    {
        Set(path, SongAnalysisState.Running, stage);
        _current = path;
        _message.Text = Name(path) + ": " + stage;
        _progress.IsIndeterminate = true;
    }

    public void Set(string path, SongAnalysisState state, string detail)
    {
        if (!_rows.TryGetValue(path, out var row))
            throw new InvalidOperationException(L("The preparation job reported an unexpected song."));
        row.State = state;
        row.Text.Text = $"{(state == SongAnalysisState.Complete ? "\u2713" : state == SongAnalysisState.Failed ? "!" : "\u2022")} {Name(path)} — {StateName(state)}"
            + (detail.Length == 0 ? "" : "\n" + detail);
        if (state == SongAnalysisState.Failed) row.Text.Foreground = Tint.Brush(Tint.Orange);
        else row.Text.ClearValue(TextBlock.ForegroundProperty);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(row.Text,
            (path.Length == 0 ? Name(path) : path) + ": " + StateName(state) + "\n" + detail);
    }

    static string Name(string path) => path.Length == 0 ? L("Instrument model") : System.IO.Path.GetFileName(path);

    static string StateName(SongAnalysisState state) => state switch
    {
        SongAnalysisState.Complete => L("Complete"),
        SongAnalysisState.Failed => L("Failed"),
        SongAnalysisState.Cancelled => L("Cancelled"),
        SongAnalysisState.Running => L("Running"),
        _ => L("Queued"),
    };

    void UpdateQueue(SongAnalysisQueue queue)
    {
        foreach (var song in SongAnalysisQueue.Summarize(queue.Items))
        {
            if (!_rows.ContainsKey(song.Path)) continue;
            var details = string.Join("\n", song.Steps.Select(step =>
                (step.Kind == SongPreparationKind.Audio ? L("Audio analysis")
                    : step.Kind == SongPreparationKind.ModelDownload ? L("Instrument model") : L("Instruments")) + ": "
                + (step.Error is { } error ? StateName(step.State) + ": " + SongBrowserPage.DisplayError(error)
                    : (step.State == SongAnalysisState.Running
                    ? Formatting.SongPreparationStage(step) : StateName(step.State)))));
            Set(song.Path, song.State, details);
            if (song.State != SongAnalysisState.Running) continue;
            _current = song.Path;
            var current = song.Steps.First(step => step.State == SongAnalysisState.Running);
            if (!_cancelRequested) _message.Text = Name(song.Path) + ": " + Formatting.SongPreparationStage(current);
            _progress.IsIndeterminate = current.Progress?.Percent is null;
            if (current.Progress?.Percent is int percent) _progress.Value = percent;
        }
    }

    public async Task<T> Run<T>(Func<SongPreparationDialog, Task<T>> work)
    {
        Task<T>? job = null;
        async Task Finish(Task<T> running)
        {
            var completed = false;
            try
            {
                await running;
                completed = true;
            }
            catch (OperationCanceledException)
            {
                if (_current is not null) Set(_current, SongAnalysisState.Cancelled, "");
                _message.Text = L("Preparation stopped. Completed work was retained.");
            }
            catch (Exception error) when (error is IOException or UnauthorizedAccessException or Win32Exception
                                          or InvalidOperationException or JsonException or TimeoutException)
            {
                if (_current is not null) Set(_current, SongAnalysisState.Failed, error.Message);
                _message.Text = error.Message;
            }
            finally
            {
                _finished = true;
                foreach (var (path, row) in _rows)
                    if (row.State is SongAnalysisState.Queued or SongAnalysisState.Running)
                        Set(path, SongAnalysisState.Cancelled, L("Not processed."));
                if (completed)
                    _message.Text = L("Finished: {0} completed, {1} failed, {2} cancelled.",
                        _rows.Values.Count(row => row.State == SongAnalysisState.Complete),
                        _rows.Values.Count(row => row.State == SongAnalysisState.Failed),
                        _rows.Values.Count(row => row.State == SongAnalysisState.Cancelled));
                _progress.Visibility = Visibility.Collapsed;
                _dialog.CloseButtonText = "";
                _dialog.IsPrimaryButtonEnabled = true;
                _dialog.DefaultButton = ContentDialogButton.Primary;
                if (_autoCloseSuccess && completed && !_cancelRequested
                    && _rows.Values.All(row => row.State == SongAnalysisState.Complete))
                    _dialog.Hide();
            }
        }
        async Task<T> Execute() => await work(this);
        _dialog.Opened += (_, _) => { job = Execute(); _ = Finish(job); };
        await Dialogs.Show(_dialog);
        return await (job ?? throw new InvalidOperationException(L("Preparation dialog did not open.")));
    }

    public static async Task RunQueue(XamlRoot root, SongAnalysisQueue queue, IReadOnlyList<string> paths, Action start)
    {
        var progress = new SongPreparationDialog(root, L("Song preparation"), paths, () =>
        {
            if (!queue.StopAndWait()) throw new InvalidOperationException(queue.StopError);
        });
        void Update() => progress.UpdateQueue(queue);
        queue.Changed += Update;
        queue.ProgressChanged += Update;
        try
        {
            await progress.Run(async _ =>
            {
                start();
                Update();
                await queue.WaitForCompletion();
                Update();
                return true;
            });
        }
        finally { queue.Changed -= Update; queue.ProgressChanged -= Update; }
    }
}
