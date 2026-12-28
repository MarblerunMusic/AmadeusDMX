using System.Text.Json;
using System.Runtime.InteropServices;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Input;
using Windows.Foundation;
using Windows.Media.Core;
using Windows.Media.Playback;
using Windows.System;

namespace AmadeusDMX;

public sealed class SongPreviewPage(AppModel model, string path, Action back)
{
    sealed class BoundaryHandle : UserControl
    {
        public BoundaryHandle()
        {
            ProtectedCursor = InputSystemCursor.Create(InputSystemCursorShape.SizeWestEast);
            Content = new Border { Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
        }
    }

    readonly CancellationTokenSource _cancellation = new();
    readonly TextBlock _status = UI.Text(L("Opening song…"), Font.Callout).Secondary().Wrap();
    readonly TextBlock _playbackError = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _editStatus = UI.Text(L("Shift-click to select a range; right-click to edit. Drag boundaries to move them."), Font.Caption).Secondary().Wrap();
    readonly List<(int Index, Button Button)> _sectionButtons = [];
    Button? _back;
    readonly Canvas _timeline = new() { Height = 190, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
    readonly ScrollViewer _scroll = new()
    {
        HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
        VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
        HorizontalScrollMode = ScrollMode.Enabled,
        VerticalScrollMode = ScrollMode.Disabled,
    };
    MediaPlayer? _player;
    readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromMilliseconds(100) };
    readonly Rectangle _playhead = new() { Width = 2, Height = 162, Fill = Tint.Brush(Tint.Orange), IsHitTestVisible = false };
    SongPreviewData? _data;
    SongFormState? _state, _confirmed;
    SongEditSnapshot? _snapshot;
    readonly HashSet<int> _selected = [];
    int _anchor = -1;
    readonly Stack<SongFormState> _undo = [], _redo = [];
    readonly Queue<(SongFormState Before, SongFormState After)> _pending = [];
    bool _processing, _analysing;
    int _dragIndex = -1;
    double _dragPosition;
    Rectangle? _dragMarker;
    Workspace? _workspace;
    double _zoom = 1;
    bool _closed;

    static readonly string[] SectionTypes =
        ["intro", "verse", "prechorus", "chorus", "bridge", "instrumental", "drop", "outro", "groove", "buildup", "breakdown"];

    public FrameworkElement Build()
    {
        var zoom = new ComboBox { ItemsSource = new[] { "1×", "2×", "4×", "8×" }, SelectedIndex = 0 };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(zoom, L("Timeline zoom"));
        zoom.SelectionChanged += (_, _) => { _zoom = Math.Pow(2, Math.Max(0, zoom.SelectedIndex)); Draw(); };
        _scroll.Content = _timeline;
        _scroll.SizeChanged += (_, _) => Draw();
        _timeline.Tapped += (_, e) =>
        {
            if (_data is not { } data || _timeline.Width <= 0) return;
            if (_player is not { } player || !player.PlaybackSession.CanSeek)
            {
                _playbackError.Text = L("This song is not ready to seek.");
                return;
            }
            var time = Math.Clamp(e.GetPosition(_timeline).X / _timeline.Width, 0, 1) * data.Duration;
            try { player.PlaybackSession.Position = TimeSpan.FromSeconds(time); }
            catch (COMException ex)
            {
                _playbackError.Text = L("Could not seek in this song: {0}", ex.Message);
                return;
            }
            _playbackError.Text = "";
            MovePlayhead();
        };
        _timer.Tick += (_, _) => MovePlayhead();
        var media = new MediaPlayerElement { AreTransportControlsEnabled = true, Height = 64 };
        try
        {
            _player = new MediaPlayer { AutoPlay = false };
            media.SetMediaPlayer(_player);
            _player.MediaFailed += (_, args) =>
            {
                var message = args.ErrorMessage;
                _playbackError.DispatcherQueue.TryEnqueue(() =>
                {
                    if (!_closed) _playbackError.Text = L("Could not play this song: {0}", message);
                });
            };
        }
        catch (COMException e)
        {
            _player?.Dispose();
            _player = null;
            media.IsEnabled = false;
            _playbackError.Text = L("Could not play this song: {0}", e.Message);
        }
        _back = UI.Button(L("Back to songs"), back);
        var header = UI.HStack(12, _back,
            UI.Text(System.IO.Path.GetFileName(path), Font.Headline).Lines(1).Grow(),
            UI.Text(L("Zoom"), Font.Caption), zoom);
        var editor = _editStatus;
        var future = new Border
        {
            Child = UI.Text(L("Space reserved for a future lighting editor"), Font.Callout).Secondary(),
            Padding = new Thickness(16), BorderThickness = new Thickness(1),
            BorderBrush = ShowUI.Ink(0.18), MinHeight = 120,
        };
        var layout = new Grid { Padding = new Thickness(16), RowSpacing = 8 };
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        foreach (var (element, row) in new (FrameworkElement, int)[]
                 { (header, 0), (_status, 1), (future, 2), (editor, 3), (_scroll, 4), (media, 5), (_playbackError, 6) })
        {
            Grid.SetRow(element, row);
            layout.Children.Add(element);
        }
        var undo = new KeyboardAccelerator { Key = VirtualKey.Z, Modifiers = VirtualKeyModifiers.Control };
        undo.Invoked += (_, e) => { if (_undo.Count > 0 && !_analysing) { Undo(); e.Handled = true; } };
        var redo = new KeyboardAccelerator { Key = VirtualKey.Y, Modifiers = VirtualKeyModifiers.Control };
        redo.Invoked += (_, e) => { if (_redo.Count > 0 && !_analysing) { Redo(); e.Handled = true; } };
        var redoAlt = new KeyboardAccelerator { Key = VirtualKey.Z, Modifiers = VirtualKeyModifiers.Control | VirtualKeyModifiers.Shift };
        redoAlt.Invoked += (_, e) => { if (_redo.Count > 0 && !_analysing) { Redo(); e.Handled = true; } };
        layout.KeyboardAccelerators.Add(undo);
        layout.KeyboardAccelerators.Add(redo);
        layout.KeyboardAccelerators.Add(redoAlt);
        _scroll.ViewChanged += (_, e) => { if (!e.IsIntermediate && _dragIndex < 0) Draw(); };
        layout.Loaded += (_, _) => { _timer.Start(); _ = Load(); };
        layout.Unloaded += (_, _) =>
        {
            _closed = true;
            _timer.Stop();
            if (!_processing)
            {
                _cancellation.Cancel();
                _cancellation.Dispose();
            }
            if (_player is { } player)
            {
                player.Pause();
                player.Source = null;
                player.Dispose();
            }
        };
        return layout;
    }

    async Task Load()
    {
        if (model.Workspace is not { } workspace)
        {
            _status.Text = L("Choose an engine workspace to open songs.");
            return;
        }
        try
        {
            var result = await SongPreview.Read(workspace, path, _cancellation.Token);
            if (_cancellation.IsCancellationRequested) return;
            if (workspace != model.Workspace)
            {
                _status.Text = L("The workspace changed. Return to songs and open this track again.");
                return;
            }
            _data = result;
            _workspace = workspace;
            _snapshot = result.Snapshot;
            _state = _confirmed = new SongFormState(result.Sections, result.Snapshot?.Saved?.Edits.Sections ?? [],
                result.Snapshot?.Saved?.Edits.Labels ?? []);
            try { if (_player is { } player) player.Source = MediaSource.CreateFromUri(new Uri(result.Source)); }
            catch (Exception e) when (e is ArgumentException or UriFormatException or IOException or COMException)
            {
                _playbackError.Text = L("Could not play this song: {0}", e.Message);
            }
            _status.Text = result.Form switch
            {
                "missing" => L("Audio analysis is not cached. Prepare this song to see its phrases."),
                "error" => L("Could not read the song form: {0}", result.Error ?? ""),
                _ => L("Offline section preview uses rules and may differ from the live show.")
                    + " " + L("The beatgrid is estimated from analysis."),
            };
            Draw();
        }
        catch (OperationCanceledException) when (_cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_cancellation.IsCancellationRequested) _status.Text = L("Could not open this song: {0}", e.Message);
        }
    }

    void Draw()
    {
        _timeline.Children.Clear();
        _sectionButtons.Clear();
        if (_data is not { } data || _scroll.ActualWidth <= 0) return;
        var width = Math.Max(1, _scroll.ActualWidth * _zoom);
        _timeline.Width = width;
        const double sectionTop = 28, sectionHeight = 34, waveTop = 70, waveHeight = 112;
        var ticks = (int)(8 * _zoom);
        for (var i = 0; i <= ticks; i++)
        {
            var x = width * i / ticks;
            var time = TimeSpan.FromSeconds(data.Duration * i / ticks);
            var label = UI.Text(time.TotalHours >= 1 ? time.ToString(@"h\:mm\:ss") : time.ToString(@"m\:ss"), Font.Caption).Secondary();
            Canvas.SetLeft(label, Math.Max(0, x - (i == ticks ? 40 : 0)));
            _timeline.Children.Add(label);
        }
        var displayed = _state?.Sections ?? data.Sections;
        for (var sectionIndex = 0; sectionIndex < displayed.Length; sectionIndex++)
        {
            var index = sectionIndex;
            var section = displayed[index];
            var start = Math.Clamp(section.Start, 0, data.Duration);
            var end = Math.Clamp(section.End, 0, data.Duration);
            if (end <= start) continue;
            var x = start / data.Duration * width;
            var w = (end - start) / data.Duration * width;
            var name = section.Label ?? SectionName(section.Name);
            var label = UI.Text(name, Font.Caption).Lines(1).Margin(4, 4, 4, 0);
            label.TextTrimming = TextTrimming.CharacterEllipsis;
            var cell = new Button
            {
                Width = w, Height = sectionHeight, MinWidth = 0, MinHeight = 0, Padding = new Thickness(0),
                Background = SectionBrush(section.Name),
                BorderBrush = _selected.Contains(index) ? Tint.Brush(Tint.White) : ShowUI.Ink(0.5),
                BorderThickness = _selected.Contains(index) ? new Thickness(2) : new Thickness(0, 0, 1, 0),
                Content = label, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            cell.Click += (_, _) => SelectSection(index, EditorKeys.ShiftDown);
            cell.Tapped += (_, e) => e.Handled = true;
            cell.ContextRequested += (_, e) =>
            {
                if (!_selected.Contains(index)) SelectSection(index, false);
                var menu = SectionMenu();
                if (e.TryGetPosition(cell, out var where)) menu.ShowAt(cell, where);
                else menu.ShowAt(cell);
                e.Handled = true;
            };
            _sectionButtons.Add((index, cell));
            var description = section.Label is null ? name : L("{0} — {1}", name, SectionName(section.Name));
            cell.Tooltip(section.Manual ? L("{0} (manual)", description) : description);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(cell, section.Manual ? L("{0} (manual)", description) : description);
            Canvas.SetLeft(cell, x);
            Canvas.SetTop(cell, sectionTop);
            _timeline.Children.Add(cell);
        }
        var bins = Math.Min(data.Peaks.Length, Math.Max(1, (int)Math.Ceiling(width)));
        var points = new PointCollection();
        var levels = new float[bins];
        for (var i = 0; i < data.Peaks.Length; i++)
            levels[(int)((long)i * bins / data.Peaks.Length)] = Math.Max(levels[(int)((long)i * bins / data.Peaks.Length)], data.Peaks[i]);
        for (var i = 0; i < bins; i++)
            points.Add(new Point((i + 0.5) * width / bins, waveTop + waveHeight / 2 * (1 - levels[i])));
        for (var i = bins - 1; i >= 0; i--)
            points.Add(new Point((i + 0.5) * width / bins, waveTop + waveHeight / 2 * (1 + levels[i])));
        _timeline.Children.Add(new Polygon { Points = points, Fill = Tint.Brush(Tint.Blue, 0.8), IsHitTestVisible = false });
        DrawBeatgrid(data, width, waveTop, waveHeight);
        for (var i = 0; i + 1 < displayed.Length; i++)
        {
            if (Math.Abs(displayed[i].End - displayed[i + 1].Start) > 1e-6) continue;
            var index = i;
            var handle = new BoundaryHandle
            {
                Width = 12, Height = sectionHeight, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            };
            handle.Tooltip(L("Drag to move this boundary; affected section types become manual."));
            Canvas.SetLeft(handle, displayed[i].End / data.Duration * width - 6);
            Canvas.SetTop(handle, sectionTop);
            handle.PointerPressed += (_, e) => BeginDrag(index, handle, e);
            handle.PointerMoved += (_, e) => Drag(handle, e);
            handle.PointerReleased += (_, e) => EndDrag(handle, e);
            handle.PointerCaptureLost += (_, _) => { if (_dragIndex == index) { _dragIndex = -1; Draw(); } };
            handle.Tapped += (_, e) => e.Handled = true;
            _timeline.Children.Add(handle);
        }
        Canvas.SetTop(_playhead, 20);
        _timeline.Children.Add(_playhead);
        MovePlayhead();
    }

    void SelectSection(int index, bool shift)
    {
        if (_analysing || _snapshot is null || _state is null) return;
        if (!shift || _anchor < 0)
        {
            _selected.Clear();
            _selected.Add(index);
            _anchor = index;
        }
        else
        {
            _selected.Clear();
            for (var i = Math.Min(_anchor, index); i <= Math.Max(_anchor, index); i++) _selected.Add(i);
        }
        var scope = _snapshot.Saved?.Scope == "copy"
            ? L("Changes apply to this copy.") : L("Changes are shared by identical copies.");
        _editStatus.Text = L("{0} sections selected. {1}", _selected.Count, scope)
            + (_processing ? " " + L("Saving changes…") : "");
        foreach (var (buttonIndex, button) in _sectionButtons)
        {
            button.BorderBrush = _selected.Contains(buttonIndex) ? Tint.Brush(Tint.White) : ShowUI.Ink(0.5);
            button.BorderThickness = _selected.Contains(buttonIndex) ? new Thickness(2) : new Thickness(0, 0, 1, 0);
        }
    }

    MenuFlyout SectionMenu()
    {
        var auto = UI.Item(L("Auto analysis"), () => _ = AutoAnalyse());
        var merge = UI.Item(L("Merge"), () => Edit((state, data, selected) =>
            SongFormEditor.Merge(state, data.Automatic, data.Snapshot!.Duration, selected)));
        var menu = UI.Menu(
            auto,
            UI.Item(L("Reset to original analysis"), () => Edit((state, data, selected) =>
                SongFormEditor.Label(state, data.Automatic, data.Snapshot!.Duration, selected, new string?[selected.Length]))),
            UI.Separator(),
            UI.Item(L("Split"), () => Edit((state, data, selected) =>
                SongFormEditor.Split(state, data.Automatic, data.Snapshot!.Duration, data.Beats, selected))),
            UI.Item(L("Rename…"), () => _ = Rename()),
            merge,
            UI.Separator());
        foreach (var type in SectionTypes)
        {
            var name = type;
            menu.Items.Add(UI.Item(SectionName(name), () => Edit((state, data, selected) =>
                SongFormEditor.Label(state, data.Automatic, data.Snapshot!.Duration, selected,
                    Enumerable.Repeat<string?>(name, selected.Length).ToArray()))));
        }
        foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = !_analysing && _selected.Count > 0;
        auto.IsEnabled = !_processing && !_analysing && _selected.Count > 0;
        merge.IsEnabled = !_analysing && _selected.Count > 1;
        return menu;
    }

    async Task Rename()
    {
        if (_state is not { } state || _data is not { Snapshot: { } snapshot } data || _selected.Count == 0) return;
        if (_timeline.XamlRoot is not { } root)
        {
            _editStatus.Text = L("Could not open the rename dialog.");
            return;
        }
        var selected = _selected.Order().ToArray();
        var current = selected.Length == 1 ? state.Sections[selected[0]].Label ?? "" : "";
        var name = await Dialogs.AskText(root, L("Rename section"), L("Custom name (empty uses the section type)"),
            current, L("Rename"));
        if (name is null || _closed) return;
        if (!ReferenceEquals(_state, state) || !selected.SequenceEqual(_selected.Order()))
        {
            _editStatus.Text = L("The selected section changed. Select it again.");
            return;
        }
        name = name.Trim();
        if (name.Length > 200)
        {
            _editStatus.Text = L("Section names must be at most 200 characters.");
            return;
        }
        Submit(SongFormEditor.Rename(state, data.Automatic, snapshot.Duration, selected,
            name.Length == 0 ? null : name));
    }

    void Edit(Func<SongFormState, SongPreviewData, int[], SongFormState> action)
    {
        if (_data is not { Snapshot: not null } data || _state is not { } state || _analysing) return;
        try { Submit(action(state, data, _selected.Order().ToArray())); }
        catch (InvalidOperationException e) { _editStatus.Text = L("Could not edit sections: {0}", L(e.Message)); }
    }

    void Submit(SongFormState next, bool record = true)
    {
        if (_state is not { } current || _snapshot is null) return;
        if (_workspace != model.Workspace)
        {
            _editStatus.Text = L("The workspace changed. Return to songs and open this track again.");
            return;
        }
        if (current.Edits.SequenceEqual(next.Edits) && current.Labels.SequenceEqual(next.Labels)) return;
        if (record) { _undo.Push(current); _redo.Clear(); }
        _pending.Enqueue((current, next));
        _state = next;
        _selected.Clear();
        _anchor = -1;
        _editStatus.Text = L("Saving changes…");
        Draw();
        if (!_processing) _ = SavePending();
    }

    void Undo()
    {
        if (_state is not { } current || !_undo.TryPop(out var previous)) return;
        _redo.Push(current);
        Submit(previous, record: false);
    }

    void Redo()
    {
        if (_state is not { } current || !_redo.TryPop(out var next)) return;
        _undo.Push(current);
        Submit(next, record: false);
    }

    async Task SavePending()
    {
        if (_workspace is not { } workspace || _snapshot is null || _confirmed is null) return;
        _processing = true;
        if (_back is not null) _back.IsEnabled = false;
        try
        {
            while (_pending.TryPeek(out var item))
            {
                if (workspace != model.Workspace)
                    throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
                if (!SongFormEditor.CanRebase(item.Before, item.After, _confirmed))
                    throw new InvalidOperationException(L("The displayed form changed. Reopen the song and try again."));
                var result = await SongPreview.Replace(workspace, path, _snapshot, _confirmed.Sections,
                    item.After.Edits, item.After.Labels, _cancellation.Token);
                _snapshot = _snapshot with { Saved = result.Saved };
                _confirmed = new SongFormState(result.Sections, item.After.Edits, item.After.Labels);
                _pending.Dequeue();
                if (workspace != model.Workspace)
                    throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
            }
            if (_state is not null && !_state.Sections.SequenceEqual(_confirmed.Sections))
            {
                _selected.Clear();
                _anchor = -1;
            }
            _state = _confirmed;
            _data = _data! with { Snapshot = _snapshot };
            if (!_closed)
            {
                _editStatus.Text = L("Section saved. It will apply the next time the song loads.");
                Draw();
            }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            _pending.Clear();
            _undo.Clear();
            _redo.Clear();
            _state = _confirmed;
            _selected.Clear();
            _data = _data! with { Snapshot = null };
            _snapshot = null;
            var message = L("Save could not be confirmed. Reopen the song before editing: {0}", e.Message);
            if (_closed) CrashLog.Write("Amadeus DMX", e, "saving song sections after leaving the editor");
            else { _editStatus.Text = message; Draw(); }
        }
        finally
        {
            _processing = false;
            if (_closed) { _cancellation.Cancel(); _cancellation.Dispose(); }
            else if (_back is not null) _back.IsEnabled = true;
        }
    }

    async Task AutoAnalyse()
    {
        if (_processing || _analysing || _state is not { } state || _snapshot is not { } snapshot
            || _data is not { } data || _workspace is not { } workspace || _selected.Count == 0) return;
        var selected = _selected.Order().ToArray();
        _analysing = true;
        if (_back is not null) _back.IsEnabled = false;
        _editStatus.Text = L("Analysing selected sections…");
        try
        {
            var names = await SongPreview.Reanalyse(workspace, path, snapshot,
                selected.Select(i => state.Sections[i]).ToArray(), _cancellation.Token);
            if (_closed) return;
            Submit(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, selected, names));
        }
        catch (OperationCanceledException) when (_cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed) _editStatus.Text = L("Could not analyse these sections: {0}", e.Message);
        }
        finally
        {
            _analysing = false;
            if (!_closed && !_processing && _back is not null) _back.IsEnabled = true;
        }
    }

    void DrawBeatgrid(SongPreviewData data, double width, double top, double height)
    {
        if (data.Beats.Length == 0) return;
        var spacing = data.Beats.Length > 1
            ? (data.Beats[^1] - data.Beats[0]) / (data.Beats.Length - 1) / data.Duration * width : 0;
        var bars = data.Bars.Select((beat, bar) => (beat, bar)).ToDictionary(pair => pair.beat, pair => pair.bar);
        var left = _scroll.HorizontalOffset - 2;
        var right = left + _scroll.ViewportWidth + 4;
        for (var i = 0; i < data.Beats.Length; i++)
        {
            var x = data.Beats[i] / data.Duration * width;
            if (x < left || x > right) continue;
            var isBar = bars.TryGetValue(i, out var bar);
            var major = isBar && bar % 8 == 0;
            if (!isBar && spacing < 8 || isBar && !major && spacing * 4 < 4) continue;
            var line = new Line
            {
                X1 = x, X2 = x, Y1 = top, Y2 = top + height, IsHitTestVisible = false,
                Stroke = Tint.Brush(Tint.White, major ? 0.75 : isBar ? 0.45 : 0.2),
                StrokeThickness = major ? 2 : isBar ? 1.2 : 0.5,
            };
            _timeline.Children.Add(line);
        }
    }

    void BeginDrag(int index, BoundaryHandle handle, PointerRoutedEventArgs e)
    {
        if (_analysing || _snapshot is null || _state is null || _data is null
            || !e.GetCurrentPoint(handle).Properties.IsLeftButtonPressed) return;
        if (_data.Beats.Length == 0)
        {
            _editStatus.Text = L("This song has no analysed beats to snap to.");
            return;
        }
        if (!handle.CapturePointer(e.Pointer)) return;
        _dragIndex = index;
        _dragPosition = _state.Sections[index].End;
        _dragMarker = new Rectangle { Width = 2, Height = 162, Fill = Tint.Brush(Tint.White), IsHitTestVisible = false };
        Canvas.SetTop(_dragMarker, 20);
        _timeline.Children.Add(_dragMarker);
        Canvas.SetLeft(_dragMarker, _dragPosition / _data.Duration * _timeline.Width);
        e.Handled = true;
    }

    void Drag(BoundaryHandle handle, PointerRoutedEventArgs e)
    {
        if (_dragIndex < 0 || _state is not { } state || _data is not { } data || _dragMarker is null) return;
        var start = Math.Max(0, state.Sections[_dragIndex].Start);
        var end = Math.Min(_snapshot!.Duration, state.Sections[_dragIndex + 1].End);
        var time = Math.Clamp(e.GetCurrentPoint(_timeline).Position.X / _timeline.Width * data.Duration, start, end);
        if (Math.Abs(time - state.Sections[_dragIndex].End) * _timeline.Width / data.Duration < 3)
        {
            _dragPosition = state.Sections[_dragIndex].End;
            Canvas.SetLeft(_dragMarker, _dragPosition / data.Duration * _timeline.Width);
            return;
        }
        var tolerance = 8 / _timeline.Width * data.Duration;
        double? snapped = Math.Abs(time - start) <= tolerance && Math.Abs(time - start) <= Math.Abs(time - end) ? start
            : Math.Abs(time - end) <= tolerance ? end
            : SongFormEditor.NearestBeat(data.Beats, time, start + 0.1, end - 0.1);
        if (snapped is null)
        {
            _editStatus.Text = L("No beat is available inside these sections.");
            return;
        }
        _dragPosition = snapped.Value;
        Canvas.SetLeft(_dragMarker, _dragPosition / data.Duration * _timeline.Width);
        e.Handled = true;
    }

    void EndDrag(BoundaryHandle handle, PointerRoutedEventArgs e)
    {
        if (_dragIndex < 0 || _state is not { } state || _data is not { } data) return;
        var index = _dragIndex;
        var position = _dragPosition;
        _dragIndex = -1;
        handle.ReleasePointerCapture(e.Pointer);
        if (Math.Abs(position - state.Sections[index].End) > 1e-6)
        {
            try { Submit(SongFormEditor.Move(state, data.Automatic, _snapshot!.Duration, index, position)); }
            catch (InvalidOperationException ex)
            {
                _editStatus.Text = L("Could not edit sections: {0}", L(ex.Message));
                Draw();
            }
        }
        else Draw();
        e.Handled = true;
    }

    void MovePlayhead()
    {
        if (_data is not { } data || _player is not { } player || _closed) return;
        var position = Math.Clamp(player.PlaybackSession.Position.TotalSeconds / data.Duration, 0, 1);
        Canvas.SetLeft(_playhead, position * _timeline.Width);
    }

    static Brush SectionBrush(string name) => name switch
    {
        "" => ShowUI.Ink(0.16),
        _ => Tint.Brush(Tint.From(Sections.SongColor(name)), 0.85),
    };

    static string SectionName(string name) => name switch
    {
        "intro" => L("Intro"), "verse" => L("Verse"), "prechorus" => L("Prechorus"),
        "chorus" => L("Chorus"), "bridge" => L("Bridge"), "instrumental" => L("Instrumental"),
        "drop" => L("Drop"), "outro" => L("Outro"), "groove" => L("Groove"),
        "buildup" => L("Buildup"), "breakdown" => L("Breakdown"), _ => L("Phrase"),
    };
}
