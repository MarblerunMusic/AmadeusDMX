using System.Text.Json;
using System.Runtime.InteropServices;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Controls.Primitives;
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
    readonly TextBlock _status = UI.Text(L("Opening song… Older analyses may need a one-time refresh."), Font.Callout).Secondary().Wrap();
    readonly TextBlock _playbackError = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly SongGenrePicker _genre = new();
    readonly TextBlock _editStatus = UI.Text(L("Shift-click to select a range; right-click to edit. Drag boundaries to move them. Press S to split at the playhead and Ctrl+S to save."), Font.Caption).Secondary().Wrap();
    readonly TextBlock _scopeStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly List<(int Index, Button Button)> _sectionButtons = [];
    Button? _back, _scopeButton, _recoverButton, _generateButton;
    SongLightingPanel? _lightingPanel;
    SongLightingDraft? _lightingDraft;
    SongLightingSelection? _lightingSelection;
    SongLightingSelection EditingSelection => model.SongLightingTarget.Selection;
    bool CanAccessLighting => SongLightingTarget.AllowsAccess(
        model.EngineRunning || model.Feed.State == FeedState.Connected,
        new(model.SelectedRig, model.SelectedSet), EditingSelection);
    CancellationTokenSource? _lightingLoadCancellation;
    int _lightingLoadVersion;
    bool _lightingLoading, _lightingReloadRequested;
    string _lightingStatus = L("Opening section lighting…");
    SongLightingSettings? _fillSettings;
    ToggleButton? _followButton;
    readonly SongTimelineFollow _follow = new();
    readonly Canvas _timeline = new() { Height = 244, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };
    readonly Canvas _gridlines = new() { Height = 230, IsHitTestVisible = false };
    readonly ScrollViewer _scroll = new()
    {
        IsTabStop = true,
        HorizontalScrollBarVisibility = ScrollBarVisibility.Auto,
        VerticalScrollBarVisibility = ScrollBarVisibility.Disabled,
        HorizontalScrollMode = ScrollMode.Enabled,
        VerticalScrollMode = ScrollMode.Disabled,
    };
    MediaPlayer? _player;
    readonly DispatcherTimer _timer = new() { Interval = TimeSpan.FromMilliseconds(100) };
    readonly Rectangle _playhead = new() { Width = 2, Height = 216, Fill = Tint.Brush(Tint.Orange), IsHitTestVisible = false };
    readonly TextBlock _momentStatus = UI.Text(L("Special moments are saved with this song."), Font.Caption).Secondary().Wrap();
    Button? _saveSongButton, _copyMomentsButton, _deleteMomentsButton;
    SongPreviewData? _data;
    SongFormState? _state, _confirmed;
    SongSpecialMoment[] _moments = [], _confirmedMoments = [];
    SongEditSnapshot? _snapshot;
    readonly HashSet<int> _selected = [];
    int _anchor = -1;
    readonly HashSet<string> _selectedMoments = [];
    readonly List<(string Id, Border Border, Windows.UI.Color Color, bool Marker)> _momentVisuals = [];
    readonly List<BoundaryHandle> _momentHandles = [];
    SongSpecialMoment[] _momentClipboard = [];
    string? _momentAnchor, _hoveredMoment;
    sealed record UndoEntry(SongFormState? Form, SongSpecialMoment[]? Moments);
    readonly Stack<UndoEntry> _undo = [], _redo = [];
    bool _processing, _analysing, _generating, _leaving, _seeking, _saveFailed, _drawing, _drawQueued, _genreLoading;
    string? _followProblem;
    bool _followedLighting;
    Task<bool>? _saveTask, _leaveTask, _scopeTask;
    Task? _saveDialogTask;
    int _dragIndex = -1;
    double _dragPosition;
    Rectangle? _dragMarker;
    string? _dragMomentId;
    string _dragMomentHandle = "start";
    double _momentDragPosition, _momentDragStart;
    Rectangle? _momentDragMarker;
    Workspace? _workspace;
    double _zoom = 1;
    double _gridLeft, _gridRight;
    bool _closed;
    MenuFlyout? _openMenu;
    bool _redrawAfterMenu;

    public bool RequiresLeaveConfirmation => _processing || _analysing || _leaving ||
        _genre.Dirty || _lightingDraft?.Dirty == true
        || _state is { } state && _confirmed is { } saved && !SongFormEditor.SameEdits(state, saved)
        || !SpecialMomentEditor.Same(_moments, _confirmedMoments);

    static readonly string[] SectionTypes =
        ["intro", "verse", "verse2", "prechorus", "chorus", "bridge", "middle", "instrumental", "instrumental2",
         "drop", "outro", "groove", "buildup", "breakdown"];

    public FrameworkElement Build()
    {
        var zoom = new ComboBox { ItemsSource = new[] { "1×", "2×", "4×", "8×" }, SelectedIndex = 0 };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(zoom, L("Timeline zoom"));
        zoom.SelectionChanged += (_, _) => { _zoom = Math.Pow(2, Math.Max(0, zoom.SelectedIndex)); Draw(); };
        _scroll.Content = _timeline;
        _scroll.SizeChanged += (_, _) => Draw();
        _timeline.AddHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler((_, e) =>
        {
            if (!EditorKeys.ControlDown) return;
            var delta = e.GetCurrentPoint(_scroll).Properties.MouseWheelDelta;
            if (delta == 0) return;
            var cursor = e.GetCurrentPoint(_scroll).Position.X;
            var fraction = _timeline.Width > 0 ? (_scroll.HorizontalOffset + cursor) / _timeline.Width : 0;
            zoom.SelectedIndex = Math.Clamp(zoom.SelectedIndex + Math.Sign(delta), 0, 3);
            _scroll.ChangeView(Math.Max(0, fraction * _timeline.Width - cursor), null, null, true);
            e.Handled = true;
        }), true);
        _scroll.AddHandler(UIElement.PointerWheelChangedEvent, new PointerEventHandler((_, e) =>
        {
            if (!EditorKeys.ControlDown && _scroll.ScrollableWidth > 0
                && e.GetCurrentPoint(_scroll).Properties.MouseWheelDelta != 0) SetFollow(false);
        }), true);
        _scroll.AddHandler(UIElement.PointerPressedEvent, new PointerEventHandler((_, e) =>
        {
            for (var element = e.OriginalSource as DependencyObject; element is not null; element = VisualTreeHelper.GetParent(element))
                if (element is ScrollBar { Orientation: Orientation.Horizontal }) { SetFollow(false); break; }
        }), true);
        _scroll.DirectManipulationStarted += (_, _) => { if (_scroll.ScrollableWidth > 0) SetFollow(false); };
        _scroll.PreviewKeyDown += (_, e) =>
        {
            if (_scroll.ScrollableWidth > 0 && e.Key is VirtualKey.Left or VirtualKey.Right
                or VirtualKey.PageUp or VirtualKey.PageDown or VirtualKey.Home or VirtualKey.End) SetFollow(false);
        };
        _timeline.PointerPressed += (_, e) =>
        {
            var point = e.GetCurrentPoint(_timeline);
            if (point.Position.Y < 70 || point.Position.Y > 182 || !point.Properties.IsLeftButtonPressed
                || !double.IsFinite(_timeline.Width) || _timeline.Width <= 0) return;
            if (!_timeline.CapturePointer(e.Pointer)) return;
            _seeking = true;
            Seek(point.Position.X / _timeline.Width);
            e.Handled = true;
        };
        _timeline.PointerMoved += (_, e) =>
        {
            if (!_seeking) return;
            Seek(e.GetCurrentPoint(_timeline).Position.X / _timeline.Width);
            e.Handled = true;
        };
        _timeline.PointerReleased += (_, e) =>
        {
            if (!_seeking) return;
            _seeking = false;
            _timeline.ReleasePointerCapture(e.Pointer);
            e.Handled = true;
        };
        _timeline.PointerCaptureLost += (_, _) => _seeking = false;
        _timer.Tick += (_, _) => MovePlayhead();
        var media = new MediaPlayerElement { AreTransportControlsEnabled = true, Height = 64 };
        try
        {
            _player = new MediaPlayer { AutoPlay = false };
            media.SetMediaPlayer(_player);
            _player.MediaEnded += (player, _) => _playbackError.DispatcherQueue.TryEnqueue(() => PlaybackEnded(player));
            _player.PlaybackSession.PlaybackStateChanged += (session, _) =>
            {
                _playbackError.DispatcherQueue.TryEnqueue(() =>
                {
                    if (!_closed && session.PlaybackState == MediaPlaybackState.Playing) _follow.PlaybackStarted();
                });
            };
            _player.MediaFailed += (player, args) =>
            {
                var message = SongPreview.PlaybackErrorDetails(args.ErrorMessage, args.Error.ToString(),
                    args.ExtendedErrorCode?.HResult);
                _playbackError.DispatcherQueue.TryEnqueue(() =>
                {
                    if (!_closed && ReferenceEquals(_player, player))
                        _playbackError.Text = L("Could not play this song: {0}", message);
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
        _back = UI.Button(L("Back to songs"), () => _ = Back());
        _genre.Control.IsEnabled = false;
        _genre.Changed += RefreshLightingPanel;
        _genre.Control.DropDownOpened += (_, _) => { if (_genre.Snapshot is null) _ = LoadGenre(); };
        var title = UI.HStack(12, _back,
            UI.Text(System.IO.Path.GetFileName(path), Font.Headline).Lines(1).Grow(),
            UI.Text(L("Genre"), Font.Caption), _genre.Control,
            UI.Text(L("Zoom"), Font.Caption), zoom);
        var header = UI.VStack(6, title,
            UI.HStack(8, new SongLightingRigMenu(model, selection => !_closed && !_processing && !_analysing && !_leaving
                && (_lightingDraft?.Dirty != true || selection == _lightingSelection)).Build()));
        _scopeButton = UI.Button(L("Make this copy independent"), () => _ = ChangeScope());
        _scopeButton.IsEnabled = false;
        _recoverButton = UI.Button(L("Recover copy edits…"), () => _ = RecoverCopy());
        _recoverButton.IsEnabled = false;
        _generateButton = UI.Button(L("Generate lighting…"), () => _ = GenerateLighting());
        _generateButton.IsEnabled = false;
        var editor = UI.VStack(4, UI.HStack(8, _scopeStatus.Grow(), _generateButton, _recoverButton, _scopeButton), _editStatus);
        _lightingPanel = new SongLightingPanel(() => _ = SaveWithDialog(), () => _ = RecoverLighting(),
            () => _ = DiscardLighting(), InvalidateLighting, LightingChanged,
            (rules, fields) => _ = FillLighting(rules, fields), () => _ = ChooseFillSettings(),
            () => _ = ChangeLightingSettings(), () => _ = CopyLighting());
        var future = _lightingPanel.Build();
        _saveSongButton = new Button { Content = L("Save") };
        _saveSongButton.Click += (_, _) => _ = SaveWithDialog();
        _copyMomentsButton = UI.Button(L("Copy"), CopyMoments);
        _copyMomentsButton.Tooltip(L("Copy selected moments (Ctrl+C)"));
        _deleteMomentsButton = UI.Button(L("Delete"), DeleteSelectedMoments);
        _deleteMomentsButton.Tooltip(L("Delete selected moments (Delete)"));
        _momentStatus.Tooltip(L("Moments may overlap. White flashes can light dark compatible show fixtures within safety limits. Strobe-free and the flash limit suppress these flashes.")
            + " " + L("Click to select moments; Shift-click selects a range and Ctrl-click selects individual moments."));
        var momentToolbar = UI.HStack(8, _momentStatus.Grow(), _copyMomentsButton, _deleteMomentsButton, _saveSongButton);
        UpdateMomentControls();
        RefreshLightingPanel();
        _followButton = new ToggleButton { Content = L("Follow playhead"), IsChecked = true }
            .Tooltip(L("Follow the playhead while the song plays. Scrolling or dragging a section boundary pauses following."));
        _followButton.Click += (_, _) => SetFollow(_followButton.IsChecked == true);
        var playback = UI.HStack(8, media.Grow(), _followButton);
        var layout = new Grid { Padding = new Thickness(16), RowSpacing = 8 };
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        layout.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        foreach (var (element, row) in new (FrameworkElement, int)[]
                 { (header, 0), (_status, 1), (future, 2), (editor, 3), (momentToolbar, 4),
                   (_scroll, 5), (playback, 6), (_playbackError, 7) })
        {
            Grid.SetRow(element, row);
            layout.Children.Add(element);
        }
        var undo = new KeyboardAccelerator { Key = VirtualKey.Z, Modifiers = VirtualKeyModifiers.Control };
        undo.Invoked += (_, e) => { if (_undo.Count > 0 && !_analysing && !_processing && !_leaving) { Undo(); e.Handled = true; } };
        var redo = new KeyboardAccelerator { Key = VirtualKey.Y, Modifiers = VirtualKeyModifiers.Control };
        redo.Invoked += (_, e) => { if (_redo.Count > 0 && !_analysing && !_processing && !_leaving) { Redo(); e.Handled = true; } };
        var redoAlt = new KeyboardAccelerator { Key = VirtualKey.Z, Modifiers = VirtualKeyModifiers.Control | VirtualKeyModifiers.Shift };
        redoAlt.Invoked += (_, e) => { if (_redo.Count > 0 && !_analysing && !_processing && !_leaving) { Redo(); e.Handled = true; } };
        layout.KeyboardAccelerators.Add(undo);
        layout.KeyboardAccelerators.Add(redo);
        layout.KeyboardAccelerators.Add(redoAlt);
        var save = new KeyboardAccelerator { Key = VirtualKey.S, Modifiers = VirtualKeyModifiers.Control };
        save.Invoked += (sender, e) =>
        {
            e.Handled = true;
            if (!_leaving && !_analysing && !_processing) _ = SaveWithDialog();
        };
        layout.KeyboardAccelerators.Add(save);
        var split = new KeyboardAccelerator { Key = VirtualKey.S };
        split.Invoked += (_, e) =>
        {
            if (!PlaybackShortcutAvailable()) return;
            e.Handled = true;
            SplitAtPlayhead();
        };
        layout.KeyboardAccelerators.Add(split);
        var play = new KeyboardAccelerator { Key = VirtualKey.Space };
        play.Invoked += (_, e) => PlaybackWithoutFocus(e, start: false);
        var start = new KeyboardAccelerator { Key = VirtualKey.Space, Modifiers = VirtualKeyModifiers.Shift };
        start.Invoked += (_, e) => PlaybackWithoutFocus(e, start: true);
        layout.KeyboardAccelerators.Add(play);
        layout.KeyboardAccelerators.Add(start);
        UIElement? keyboardRoot = null;
        KeyEventHandler previewKeyDown = (_, e) =>
        {
            if (_selectedMoments.Count > 0 && MomentShortcutAvailable())
            {
                if (e.OriginalKey == VirtualKey.Delete && !EditorKeys.ControlDown && !EditorKeys.AltDown)
                {
                    e.Handled = true;
                    if (!e.KeyStatus.WasKeyDown) DeleteSelectedMoments();
                    return;
                }
                if (e.OriginalKey == VirtualKey.C && EditorKeys.ControlDown && !EditorKeys.AltDown && !EditorKeys.ShiftDown)
                {
                    e.Handled = true;
                    if (!e.KeyStatus.WasKeyDown) CopyMoments();
                    return;
                }
            }
            if (e.OriginalKey != VirtualKey.Space || EditorKeys.ControlDown || EditorKeys.AltDown || !PlaybackShortcutAvailable()) return;
            e.Handled = true;
            if (e.KeyStatus.WasKeyDown) return;
            if (EditorKeys.ShiftDown) Seek(0);
            else TogglePlayback();
        };
        _scroll.ViewChanged += (_, _) => RefreshBeatgrid();
        layout.Loaded += (_, _) =>
        {
            model.SongEditor = this;
            model.PropertyChanged += LightingModelChanged;
            model.SongLightingTarget.PropertyChanged += LightingTargetChanged;
            model.Feed.PropertyChanged += LightingFeedChanged;
            if (layout.XamlRoot?.Content is UIElement root)
            {
                keyboardRoot = root;
                keyboardRoot.PreviewKeyDown += previewKeyDown;
            }
            _back.Focus(FocusState.Programmatic);
            _timer.Start();
            _ = Load();
            _ = LoadGenre();
        };
        layout.Unloaded += (_, _) =>
        {
            _closed = true;
            model.PropertyChanged -= LightingModelChanged;
            model.SongLightingTarget.PropertyChanged -= LightingTargetChanged;
            model.Feed.PropertyChanged -= LightingFeedChanged;
            _lightingLoadCancellation?.Cancel();
            if (keyboardRoot is not null) keyboardRoot.PreviewKeyDown -= previewKeyDown;
            if (ReferenceEquals(model.SongEditor, this))
            {
                model.SongEditor = null;
                _timeline.DispatcherQueue.TryEnqueue(model.ApplyDeferredWorkspace);
            }
            _timer.Stop();
            if (!_processing)
            {
                _cancellation.Cancel();
                _cancellation.Dispose();
            }

            if (_player is { } player)
            {
                if (player.PlaybackSession.CanPause) player.Pause();
                player.Source = null;
                media.SetMediaPlayer(null);
                player.Dispose();
                _player = null;
            }
        };
        return layout;
    }

    async Task Back()
    {
        if (await ConfirmLeave()) back();
    }

    public async Task<bool> ConfirmLeave()
    {
        if (_leaveTask is { } existing) return await existing;
        var task = ConfirmLeaveCore();
        _leaveTask = task;
        try { return await task; }
        finally { if (ReferenceEquals(_leaveTask, task)) _leaveTask = null; }
    }

    async Task<bool> ConfirmLeaveCore()
    {
        _leaving = true;
        try
        {
            if (_generating)
            {
                await Dialogs.Alert(_timeline.XamlRoot, L("Lighting preparation in progress"),
                    L("Wait for lighting preparation to finish before leaving."));
                return false;
            }
            if (_analysing)
            {
                await Dialogs.Alert(_timeline.XamlRoot, L("Analysis in progress"),
                    L("Wait for the selected sections to finish analysing before leaving."));
                return false;
            }
            if (_scopeTask is { } changing && !await changing) return false;
            if (_saveTask is { } saving && !await saving) return false;
            if (!RequiresDirtyPrompt()) return true;
            if (_timeline.XamlRoot is not { } root)
            {
                _editStatus.Text = L("Could not open the save dialog.");
                return false;
            }
            var result = await Dialogs.Show(new ContentDialog
            {
                XamlRoot = root, Title = L("Save song changes?"),
                Content = L("Save your changes before leaving this song?"),
                PrimaryButtonText = L("Save"), SecondaryButtonText = L("Don't save"),
                CloseButtonText = L("Cancel"), DefaultButton = ContentDialogButton.Primary,
            });
            if (result == ContentDialogResult.Primary) return await Save();
            if (result != ContentDialogResult.Secondary) return false;
            _state = _confirmed;
            _moments = _confirmedMoments.ToArray();
            if (_genre.Snapshot is { } genre) _genre.SetSnapshot(genre);
            _lightingDraft?.Discard();
            _undo.Clear(); _redo.Clear(); _selected.Clear(); _anchor = -1;
            QueueDraw();
            return true;
        }
        finally
        {
            _leaving = false;
            if (!_closed) { UpdateScope(); RefreshLightingPanel(); }
            if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    bool RequiresDirtyPrompt() => _genre.Dirty
        || _lightingDraft?.Dirty == true
        || _state is { } state && _confirmed is { } saved && !SongFormEditor.SameEdits(state, saved)
        || !SpecialMomentEditor.Same(_moments, _confirmedMoments);

    async Task LoadGenre()
    {
        if (_genreLoading || _closed || _genre.Snapshot is not null) return;
        if (model.Workspace is not { } workspace)
        {
            _editStatus.Text = L("Choose an engine workspace to edit the song's genre.");
            return;
        }
        _genreLoading = true;
        _genre.Control.IsEnabled = false;
        try
        {
            var snapshot = await SongGenre.Read(workspace, path, _cancellation.Token);
            if (!_closed && workspace == model.Workspace) _genre.SetSnapshot(snapshot);
        }
        catch (OperationCanceledException) when (_cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed) _editStatus.Text = L("Could not read the song's genre: {0}", e.Message);
        }
        finally
        {
            _genreLoading = false;
            if (!_closed) _genre.Control.IsEnabled = !_processing && _lightingDraft?.Dirty != true;
        }
    }

    async Task Load()
    {
        if (model.Workspace is not { } workspace)
        {
            _status.Text = L("Choose an engine workspace to open songs.");
            return;
        }
        var activity = model.BeginSongActivity(L("Loading song…"));
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(_cancellation.Token);
        try
        {
            if (_timeline.XamlRoot is not { } root) throw new InvalidOperationException(L("Could not open the confirmation dialog."));
            var progress = new SongPreparationDialog(root, L("Loading song…"), [path], cancellation.Cancel,
                autoCloseSuccess: true);
            var result = await progress.Run(async view =>
            {
                view.Start(path, L("Loading song…"));
                var read = await SongPreview.Read(workspace, path, cancellation.Token);
                view.Set(path, read.Form == "error" ? SongAnalysisState.Failed : SongAnalysisState.Complete,
                    read.Form == "missing" ? L("Audio analysis is not cached. Prepare this song to see its phrases.") : read.Error ?? "");
                return read;
            });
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
            _moments = _confirmedMoments = result.Moments?.ToArray() ?? [];
            _momentStatus.Text = result.MomentError is { } momentError
                ? L("Saved special moments could not be read: {0}", momentError)
                : L("{0} special moments. They apply on the next song load and sharing follows the song's section scope.",
                    _moments.Length);
            UpdateScope();
            UpdateMomentControls();
            try { if (_player is { } player) player.Source = MediaSource.CreateFromUri(new Uri(result.Source)); }
            catch (Exception e) when (e is ArgumentException or UriFormatException or IOException or COMException)
            {
                _playbackError.Text = L("Could not play this song: {0}", e.Message);
            }
            _status.Text = result.Form switch
            {
                "missing" => L("Audio analysis is not cached. Prepare this song to see its phrases."),
                "error" => L("Could not read the song form: {0}", result.Error ?? ""),
                _ => L("Offline section preview uses rules and may differ from the live show."),
            };
            _status.Text += " " + (result.GridStatus switch
            {
                "virtualdj" => L("Waveform beatgrid: VirtualDJ."),
                "missing" => L("Waveform beatgrid: Amadeus analysis (no VirtualDJ grid found)."),
                "virtualdj_fluid" => L("Waveform beatgrid: VirtualDJ (variable tempo)."),
                "mixxx" => L("Waveform beatgrid: Mixxx. Bar positions are estimated from its first saved beat."),
                "djay" => L("Waveform beats: Amadeus analysis (djay Pro)."),
                "mixxx_missing" => L("Waveform beatgrid: Amadeus analysis (no Mixxx grid found)."),
                "mixxx_unsupported" => L("Waveform beatgrid: Amadeus analysis (this Mixxx grid is not supported yet)."),
                "mixxx_stale" => L("Waveform beatgrid: Amadeus analysis (the Mixxx file details do not match)."),
                "mixxx_ambiguous" => L("Waveform beatgrid: Amadeus analysis (multiple Mixxx entries match)."),
                "mixxx_invalid" => L("Waveform beatgrid: Amadeus analysis (the Mixxx grid is invalid)."),
                "mixxx_error" => L("Waveform beatgrid: Amadeus analysis (the Mixxx database could not be read)."),
                "unsupported" => L("Waveform beatgrid: Amadeus analysis (this VirtualDJ grid is not supported yet)."),
                "stale" => L("Waveform beatgrid: Amadeus analysis (the VirtualDJ file details do not match)."),
                "ambiguous" => L("Waveform beatgrid: Amadeus analysis (multiple VirtualDJ entries match)."),
                "invalid" => L("Waveform beatgrid: Amadeus analysis (the VirtualDJ grid is invalid)."),
                _ => L("Waveform beatgrid: Amadeus analysis (the VirtualDJ database could not be read)."),
            });
            Draw();
            InvalidateLighting();
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            if (!_closed) _status.Text = L("Song loading cancelled. Return to songs and open it again.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_cancellation.IsCancellationRequested) _status.Text = L("Could not open this song: {0}", e.Message);
        }
        finally { model.EndSongActivity(activity); }
    }

    void Draw()
    {
        if (_closed) return;
        if (_drawing) { QueueDraw(); return; }
        _drawing = true;
        try { DrawTimeline(); }
        finally { _drawing = false; }
    }

    void QueueDraw()
    {
        if (_closed || _drawQueued) return;
        _drawQueued = true;
        if (_timeline.DispatcherQueue.TryEnqueue(() =>
            {
                _drawQueued = false;
                if (!_closed) Draw();
            })) return;
        _drawQueued = false;
        if (!_closed) _editStatus.Text = L("Could not refresh the song editor.");
    }

    void DrawTimeline()
    {
        if (_timeline.XamlRoot is { } root && FocusManager.GetFocusedElement(root) is { } focused
            && _sectionButtons.Any(section => ReferenceEquals(section.Button, focused)))
            _back?.Focus(FocusState.Programmatic);
        else if (_timeline.XamlRoot is { } momentRoot && FocusManager.GetFocusedElement(momentRoot) is { } momentFocus
                 && _momentHandles.Any(handle => ReferenceEquals(handle, momentFocus)))
            _scroll.Focus(FocusState.Programmatic);
        _timeline.Children.Clear();
        _sectionButtons.Clear();
        _momentVisuals.Clear();
        _momentHandles.Clear();
        _hoveredMoment = null;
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
                BorderBrush = SectionBorder(index),
                BorderThickness = SectionBorderThickness(index),
                Content = label, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            cell.Click += (_, _) => SelectSection(index, EditorKeys.ShiftDown);
            cell.Tapped += (_, e) => e.Handled = true;
            cell.ContextRequested += (_, e) =>
            {
                if (!_selected.Contains(index)) SelectSection(index, false);
                var positioned = e.TryGetPosition(cell, out var where);
                var menu = SectionMenu(positioned ? start + where.X / w * (end - start) : null);
                _openMenu = menu;
                menu.Closed += (_, _) =>
                {
                    if (ReferenceEquals(_openMenu, menu)) _openMenu = null;
                    if (_redrawAfterMenu) { _redrawAfterMenu = false; Draw(); }
                };
                if (positioned) menu.ShowAt(cell, where);
                else menu.ShowAt(cell);
                e.Handled = true;
            };
            _sectionButtons.Add((index, cell));
            var description = section.Label is null ? name : L("{0} — {1}", name, SectionName(section.Name));
            if (_lightingDraft is { } lighting && index < lighting.Data.Sections.Length
                && lighting.MissingFields(index).Length > 0)
                description = L("{0} — blank lighting choices", description);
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
        _gridlines.Width = width;
        _timeline.Children.Add(_gridlines);
        DrawBeatgrid(data, width, waveTop, waveHeight);
        for (var i = 0; i + 1 < displayed.Length; i++)
        {
            if (Math.Abs(displayed[i].End - displayed[i + 1].Start) > 1e-6) continue;
            var index = i;
            var handle = new BoundaryHandle
            {
                Width = 12, Height = sectionHeight, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            };
            handle.Tooltip(L("Drag to move this boundary; affected section types become manual. It snaps to available beats and moves freely outside the grid."));
            Canvas.SetLeft(handle, displayed[i].End / data.Duration * width - 6);
            Canvas.SetTop(handle, sectionTop);
            handle.PointerPressed += (_, e) => BeginDrag(index, handle, e);
            handle.PointerMoved += (_, e) => Drag(handle, e);
            handle.PointerReleased += (_, e) => EndDrag(handle, e);
            handle.PointerCaptureLost += (_, _) => { if (_dragIndex == index) { _dragIndex = -1; Draw(); } };
            handle.Tapped += (_, e) => e.Handled = true;
            _timeline.Children.Add(handle);
        }
        var momentLane = new Border
        {
            Width = width, Height = 46, Background = Tint.Brush(Tint.Gray, 0.18),
        };
        momentLane.ContextRequested += (_, e) =>
        {
            if (!CanEditMoments() || !e.TryGetPosition(_timeline, out var where)) return;
            ShowMomentMenu(momentLane, e.TryGetPosition(momentLane, out var local) ? local : default,
                Math.Clamp(where.X / width * data.Duration, 0, data.Duration));
            e.Handled = true;
        };
        Canvas.SetTop(momentLane, 190);
        _timeline.Children.Add(momentLane);
        var laneName = UI.Text(L("Special moments"), Font.Caption).Secondary();
        laneName.IsHitTestVisible = false;
        Canvas.SetLeft(laneName, 4);
        Canvas.SetTop(laneName, 194);
        _timeline.Children.Add(laneName);
        foreach (var moment in _moments)
        {
            if (moment.Kind != "hard_transition")
            {
                var (start, end) = SpecialMomentEditor.Bounds(moment);
                var band = new Border
                {
                    Width = (end - start) / data.Duration * width, Height = 22,
                    Background = Tint.Brush(MomentTint(moment.Kind), 0.22),
                };
                TrackMomentVisual(moment.Id, band, MomentTint(moment.Kind), false);
                band.PointerPressed += (_, e) =>
                {
                    if (!CanEditMoments() || !e.GetCurrentPoint(band).Properties.IsLeftButtonPressed) return;
                    SelectMoment(moment.Id, EditorKeys.ShiftDown, EditorKeys.ControlDown);
                    _scroll.Focus(FocusState.Programmatic);
                    e.Handled = true;
                };
                band.ContextRequested += (_, e) =>
                {
                    if (!CanEditMoments()) return;
                    var position = e.TryGetPosition(_timeline, out var where)
                        ? Math.Clamp(where.X / width * data.Duration, 0, data.Duration) : start;
                    ShowMomentMenu(band, e.TryGetPosition(band, out var local) ? local : default, position, moment.Id);
                    e.Handled = true;
                };
                Canvas.SetLeft(band, start / data.Duration * width);
                Canvas.SetTop(band, 195);
                _timeline.Children.Add(band);
            }
        }
        foreach (var moment in _moments)
        {
            void AddMarker(double position, string handle, string title)
            {
                var face = new Border
                {
                    Background = Tint.Brush(MomentTint(moment.Kind)),
                    Child = new TextBlock
                    {
                        Text = moment.Kind == "hard_transition" ? "│" : handle == "end" && moment.Kind == "hit" ? "■" : "●",
                        FontSize = 10, HorizontalAlignment = HorizontalAlignment.Center,
                        VerticalAlignment = VerticalAlignment.Center, IsHitTestVisible = false,
                    },
                };
                var marker = new BoundaryHandle
                {
                    Width = 14, Height = moment.Kind is "prechorus_drop" or "hit" ? 14 : 26,
                    IsTabStop = true, Content = face,
                };
                _momentHandles.Add(marker);
                TrackMomentVisual(moment.Id, face, MomentTint(moment.Kind), true);
                var label = L("{0} at {1}", title, TimeSpan.FromSeconds(position).ToString(@"m\:ss\.f"));
                marker.Tooltip(moment.Kind == "hit" && handle == "end"
                    ? L("{0}. Drag to adjust the hit's fade end. Right-click to edit or delete.", label)
                    : L("{0}. Drag to move; beat-aligned moments snap to the displayed beatgrid, and section transitions snap to section boundaries. Right-click to edit or delete.", label));
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(marker,
                    L("{0}. {1}. Drag to move; right-click to edit or delete.", L("Special moment"), label));
                marker.PointerPressed += (_, e) => BeginMomentDrag(moment.Id, handle, marker, e);
                marker.PointerMoved += (_, e) => DragMoment(marker, e);
                marker.PointerReleased += (_, e) => EndMomentDrag(marker, e);
                marker.PointerCaptureLost += (_, _) =>
                {
                    if (_dragMomentId == moment.Id) { _dragMomentId = null; _momentDragMarker = null; Draw(); }
                };
                marker.Tapped += (_, e) => e.Handled = true;
                marker.ContextRequested += (_, e) =>
                {
                    if (!CanEditMoments()) return;
                    var at = e.TryGetPosition(_timeline, out var where)
                        ? Math.Clamp(where.X / width * data.Duration, 0, data.Duration) : position;
                    ShowMomentMenu(marker, e.TryGetPosition(marker, out var local) ? local : default, at, moment.Id);
                    e.Handled = true;
                };
                Canvas.SetLeft(marker, position / data.Duration * width - marker.Width / 2);
                Canvas.SetTop(marker, moment.Kind == "prechorus_drop"
                    ? handle == "start" ? 190 : handle == "end" ? 205 : 220
                    : moment.Kind == "hit" ? handle == "lead" ? 190 : handle == "start" ? 205 : 220 : 198);
                _timeline.Children.Add(marker);
            }
            AddMarker(moment.Time, "start", moment.Kind == "prechorus_drop" ? L("Fade start") : MomentName(moment.Kind));
            if (moment.Kind == "hit")
            {
                AddMarker(moment.LeadStart ?? moment.Time, "lead", L("Hit lead-up start"));
                AddMarker(moment.Time + moment.Duration, "end", L("Hit fade end"));
            }
            if (moment.Kind == "prechorus_drop")
            {
                AddMarker(moment.Time + moment.Duration, "end", L("Fade end"));
                AddMarker(moment.Release ?? moment.Time + moment.Duration, "release", L("Release"));
            }
        }
        RefreshMomentVisuals();
        Canvas.SetTop(_playhead, 20);
        _timeline.Children.Add(_playhead);
        MovePlayhead();
    }

    void SelectSection(int index, bool shift)
    {
        if (_analysing || _processing || _leaving || _snapshot is null || _state is null) return;
        _selectedMoments.Clear();
        _momentAnchor = null;
        RefreshMomentVisuals();
        UpdateMomentControls();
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
        _editStatus.Text = L("{0} sections selected. {1}", _selected.Count, scope);
        foreach (var (buttonIndex, button) in _sectionButtons)
        {
            button.BorderBrush = SectionBorder(buttonIndex);
            button.BorderThickness = SectionBorderThickness(buttonIndex);
        }
        UpdateScope();
        RefreshLightingPanel();
    }

    MenuFlyout SectionMenu(double? pointed)
    {
        var auto = UI.Item(L("Auto analysis"), () => _ = AutoAnalyse());
        var merge = UI.Item(L("Merge"), () => Edit((state, data, selected) =>
            SongFormEditor.Merge(state, data.Automatic, data.Snapshot!.Duration, selected)));
        var splitHere = UI.Item(L("Split here"), () => Edit((state, data, selected) =>
            SongFormEditor.Split(state, data.Automatic, data.Snapshot!.Duration, data.Beats, selected, pointed)));
        var menu = UI.Menu(
            auto,
            UI.Item(L("Reset to original analysis"), () => Edit((state, data, selected) =>
                SongFormEditor.Label(state, data.Automatic, data.Snapshot!.Duration, selected, new string?[selected.Length]))),
            new MenuFlyoutSeparator { Margin = new Thickness(0, 5, 0, 5) },
            splitHere,
            UI.Item(L("Split in half"), () => Edit((state, data, selected) =>
                SongFormEditor.Split(state, data.Automatic, data.Snapshot!.Duration, data.Beats, selected))),
            UI.Item(L("Rename…"), () => _ = Rename()),
            merge,
            new MenuFlyoutSeparator { Margin = new Thickness(0, 5, 0, 5) });
        foreach (var type in SectionTypes)
        {
            var name = type;
            menu.Items.Add(UI.Item(SectionName(name), () => Edit((state, data, selected) =>
                SongFormEditor.Label(state, data.Automatic, data.Snapshot!.Duration, selected,
                    Enumerable.Repeat<string?>(name, selected.Length).ToArray()))));
        }
        foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = !_processing && !_leaving && !_analysing && _selected.Count > 0;
        auto.IsEnabled = !_processing && !_leaving && !_analysing && _selected.Count > 0;
        merge.IsEnabled = !_processing && !_leaving && !_analysing && _selected.Count > 1;
        splitHere.IsEnabled = splitHere.IsEnabled && pointed is not null && _selected.Count == 1;
        return menu;
    }

    void SplitAtPlayhead()
    {
        if (_player is not { } player || _data is not { } data || _state is not { } state) return;
        var time = player.PlaybackSession.Position.TotalSeconds;
        var index = Array.FindIndex(state.Sections, section => section.Start < time && time < section.End);
        if (index < 0)
        {
            _editStatus.Text = L("Move the playhead inside a section to split it.");
            return;
        }
        Edit((current, loaded, _) => SongFormEditor.Split(current, loaded.Automatic, loaded.Snapshot!.Duration,
            data.Beats, [index], time));
    }

    void TrackMomentVisual(string id, Border visual, Windows.UI.Color color, bool marker)
    {
        _momentVisuals.Add((id, visual, color, marker));
        visual.PointerEntered += (_, _) => { _hoveredMoment = id; RefreshMomentVisuals(); };
        visual.PointerExited += (_, _) =>
        {
            if (_hoveredMoment == id) { _hoveredMoment = null; RefreshMomentVisuals(); }
        };
    }

    void RefreshMomentVisuals()
    {
        foreach (var (id, visual, color, marker) in _momentVisuals)
        {
            var selected = _selectedMoments.Contains(id);
            var hover = _hoveredMoment == id;
            var mix = hover ? 0.45 : 0;
            var mixed = selected ? Windows.UI.Color.FromArgb(255, 150, 200, 255) : Windows.UI.Color.FromArgb(255,
                (byte)(color.R + (255 - color.R) * mix),
                (byte)(color.G + (255 - color.G) * mix),
                (byte)(color.B + (255 - color.B) * mix));
            visual.Background = Tint.Brush(mixed, marker ? 1 : selected ? 0.8 : hover ? 0.65 : 0.22);
        }
    }

    void SelectMoment(string id, bool shift, bool control)
    {
        if (!CanEditMoments() || _moments.All(moment => moment.Id != id)) return;
        _momentAnchor = SpecialMomentEditor.Select(_moments, _selectedMoments, _momentAnchor, id, shift, control);
        RefreshMomentVisuals();
        UpdateMomentControls();
    }

    void ShowMomentMenu(FrameworkElement target, Windows.Foundation.Point where, double position, string? id = null)
    {
        if (!CanEditMoments()) return;
        if (id is not null && !_selectedMoments.Contains(id)) SelectMoment(id, false, false);
        var paste = UI.Item(L("Paste moments"), () => PasteMoments(position));
        paste.IsEnabled = _momentClipboard.Length > 0;
        var menu = UI.Menu(
            paste,
            new MenuFlyoutSeparator(),
            UI.Item(MomentName("hit"), () => AddMoment("hit", position)),
            UI.Item(MomentName("prechorus_drop"), () => AddMoment("prechorus_drop", position)),
            UI.Item(MomentName("final_hit_fade"), () => AddMoment("final_hit_fade", position)),
            UI.Item(MomentName("hard_transition"), () => AddMoment("hard_transition", position)));
        if (id is not null)
        {
            menu.Items.Insert(0, UI.Item(L("Edit moment…"), () => EditMoment(id)));
            menu.Items.Insert(1, UI.Item(L("Copy selected moments"), CopyMoments));
            menu.Items.Insert(2, UI.Item(_selectedMoments.Count == 1 ? L("Delete moment") : L("Delete selected moments"),
                DeleteSelectedMoments));
            menu.Items.Insert(3, new MenuFlyoutSeparator());
        }
        TrackMomentMenu(menu);
        menu.ShowAt(target, where);
    }

    void TrackMomentMenu(MenuFlyout menu)
    {
        _openMenu = menu;
        menu.Closed += (_, _) =>
        {
            if (ReferenceEquals(_openMenu, menu)) _openMenu = null;
            if (_redrawAfterMenu) { _redrawAfterMenu = false; Draw(); }
        };
    }

    bool CanEditMoments() => !_analysing && !_processing && !_leaving
        && _data is { Form: "ready", MomentError: null, Snapshot: not null }
        && _state is not null;

    static string MomentName(string kind) => kind switch
    {
        "hit" => L("Hit"),
        "prechorus_drop" => L("Pre-chorus drop"),
        "final_hit_fade" => L("Final hit and fade"),
        "hard_transition" => L("Hard transition"),
        _ => kind,
    };

    void AddMoment(string kind, double position)
    {
        if (!CanEditMoments() || _data is not { } data || _state is not { } state) return;
        var time = Math.Clamp(position, 0, Math.Max(0, data.Duration - 0.25));
        var duration = kind switch
        {
            "hit" => 0.2,
            "prechorus_drop" => 2.0,
            "final_hit_fade" => 5.0,
            _ => 0.0,
        };
        if (kind == "hard_transition")
        {
            var boundaries = state.Sections.Skip(1).Select(section => section.Start).ToArray();
            if (boundaries.Length == 0) { _momentStatus.Text = L("Add a section boundary before placing a hard transition."); return; }
            time = boundaries.OrderBy(boundary => Math.Abs(boundary - position)).First();
        }
        else if (kind == "prechorus_drop")
        {
            duration = Math.Min(2.0, data.Duration - time);
        }
        else if (kind == "final_hit_fade")
        {
            var earliest = Math.Max(state.Sections.LastOrDefault()?.Start ?? 0, data.Duration - 30);
            if (earliest > data.Duration - 0.25)
            {
                _momentStatus.Text = L("Special-moment duration is outside its allowed range.");
                return;
            }
            time = Math.Clamp(position, earliest, data.Duration - 0.25);
            duration = data.Duration - time;
        }
        try
        {
            var next = SpecialMomentEditor.Add(_moments, kind, time, duration, state.Sections, data.Duration,
                kind == "prechorus_drop" ? Math.Min(data.Duration, time + duration + 1) : null, data.Beats);
            SetMoments(next, record: true);
        }
        catch (InvalidOperationException e) { _momentStatus.Text = L("Could not add the special moment: {0}", L(e.Message)); }
    }

    void SetMoments(SongSpecialMoment[] next, bool record)
    {
        if (SpecialMomentEditor.Same(_moments, next)) return;
        if (record) { _undo.Push(new(null, _moments.ToArray())); _redo.Clear(); }
        _moments = next;
        UpdateMomentControls();
        Draw();
    }

    static SongSpecialMoment[] ReanchorMoments(SongPreviewSection[] sections,
        SongSpecialMoment[] moments, double duration)
    {
        if (duration <= 0 || sections.Length == 0 || moments.Length == 0) return moments;
        var hard = sections.Skip(1).Select(section => section.Start).ToArray();
        return moments.Select(moment =>
        {
            if (moment.Kind == "hard_transition" && hard.Length > 0)
                return moment with { Time = hard.OrderBy(time => Math.Abs(time - moment.Time)).First() };
            if (moment.Kind == "final_hit_fade")
            {
                if (moment.Time >= sections[^1].Start - 0.001
                    && Math.Abs(moment.Time + moment.Duration - duration) <= 0.001)
                    return moment;
                var time = Math.Max(sections[^1].Start, duration - Math.Clamp(moment.Duration, 0.25, 30));
                if (duration - time >= 0.25 && duration - time <= 30)
                    return moment with { Time = time, Duration = duration - time };
            }
            return moment;
        }).OrderBy(moment => moment.Time).ToArray();
    }

    async void EditMoment(string id)
    {
        if (!CanEditMoments() || _data is not { } data || _state is not { } state
            || _moments.FirstOrDefault(moment => moment.Id == id) is not { } moment
            || _timeline.XamlRoot is not { } root) return;
        var kind = new ComboBox
        {
            ItemsSource = SpecialMomentEditor.Kinds.Select(MomentName).ToArray(),
            SelectedIndex = Array.IndexOf(SpecialMomentEditor.Kinds, moment.Kind),
            MinWidth = 220,
        };
        var time = new NumberBox
        {
            Header = L("Time (seconds)"), Value = moment.Time, Minimum = 0, Maximum = data.Duration,
            SmallChange = 0.1, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact,
        };
        var length = new NumberBox
        {
            Header = L("Duration (seconds)"), Value = moment.Duration, Minimum = 0, Maximum = data.Duration,
            SmallChange = 0.1, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact,
        };
        var release = new NumberBox
        {
            Header = L("Release (seconds)"), Value = moment.Release ?? moment.Time + moment.Duration,
            Minimum = 0, Maximum = data.Duration,
            SmallChange = 0.1, SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact,
        };
        var leadStart = new NumberBox
        {
            Header = L("Hit lead-up start (seconds)"),
            Value = moment.Kind == "hit" ? moment.LeadStart ?? moment.Time : SpecialMomentEditor.HitLeadStart(moment.Time, data.Beats),
            Minimum = 0, Maximum = data.Duration, SmallChange = 0.1,
            SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact,
        };
        var leadLevel = new NumberBox
        {
            Header = L("Hit lead-up minimum (%)"), Value = (moment.LeadLevel ?? 0.3) * 100,
            Minimum = 0, Maximum = 100, SmallChange = 1,
            SpinButtonPlacementMode = NumberBoxSpinButtonPlacementMode.Compact,
        };
        void ShowFields()
        {
            var selected = kind.SelectedIndex >= 0 ? SpecialMomentEditor.Kinds[kind.SelectedIndex] : "";
            release.Visibility = selected == "prechorus_drop" ? Visibility.Visible : Visibility.Collapsed;
            leadStart.Visibility = leadLevel.Visibility = selected == "hit" ? Visibility.Visible : Visibility.Collapsed;
        }
        kind.SelectionChanged += (_, _) => ShowFields();
        ShowFields();
        var dialog = new ContentDialog
        {
            XamlRoot = root, Title = L("Edit special moment"),
            Content = new ScrollViewer { MaxHeight = 400, Content = UI.VStack(10,
                UI.Text(L("Type")), kind, time, length, release, leadStart, leadLevel) },
            PrimaryButtonText = L("Save"), CloseButtonText = L("Cancel"), DefaultButton = ContentDialogButton.Primary,
        };
        if (await Dialogs.Show(dialog) != ContentDialogResult.Primary || _closed || _processing || _leaving
            || _moments.All(item => item.Id != id)) return;
        if (kind.SelectedIndex < 0 || !double.IsFinite(time.Value) || !double.IsFinite(length.Value))
        {
            _momentStatus.Text = L("Enter a valid moment type, time, and duration.");
            return;
        }
        var selectedKind = SpecialMomentEditor.Kinds[kind.SelectedIndex];
        var selectedTime = Math.Clamp(time.Value, 0, data.Duration);
        if (selectedKind == "hard_transition")
        {
            var anchors = state.Sections.Skip(1).Select(section => section.Start).ToArray();
            if (anchors.Length == 0) { _momentStatus.Text = L("No valid section boundary is available for this moment."); return; }
            selectedTime = anchors.OrderBy(anchor => Math.Abs(anchor - selectedTime)).First();
        }
        else if (data.Beats.Length > 0 && selectedTime >= data.Beats[0] && selectedTime <= data.Beats[^1]
                 && SongFormEditor.NearestBeat(data.Beats, selectedTime, 0, data.Duration) is { } beat)
            selectedTime = beat;
        try
        {
            SetMoments(SpecialMomentEditor.Update(_moments, id, selectedKind, selectedTime, length.Value,
                state.Sections, data.Duration, selectedKind == "prechorus_drop" ? release.Value : null,
                selectedKind == "hit" ? leadStart.Value : null,
                selectedKind == "hit" ? leadLevel.Value / 100 : null), record: true);
        }
        catch (InvalidOperationException e) { _momentStatus.Text = L("Could not edit the special moment: {0}", L(e.Message)); }
    }

    void CopyMoments()
    {
        if (!CanEditMoments() || _selectedMoments.Count == 0) return;
        _momentClipboard = _moments.Where(moment => _selectedMoments.Contains(moment.Id)).ToArray();
        _momentStatus.Text = L("{0} moments copied. Right-click the timeline to paste.", _momentClipboard.Length);
    }

    void PasteMoments(double position)
    {
        if (!CanEditMoments() || _data is not { } data || _state is not { } state) return;
        try
        {
            var (next, added) = SpecialMomentEditor.Paste(_moments, _momentClipboard, position, state.Sections, data.Duration);
            SetMoments(next, record: true);
            _selectedMoments.Clear();
            _selectedMoments.UnionWith(added);
            _momentAnchor = added[0];
            RefreshMomentVisuals();
            UpdateMomentControls();
            var actual = next.Where(moment => added.Contains(moment.Id))
                .Min(moment => SpecialMomentEditor.Bounds(moment).Start);
            if (Math.Abs(actual - position) > 0.001)
                _momentStatus.Text = L("Pasted at the nearest section boundary. Save your changes.");
        }
        catch (InvalidOperationException e) { _momentStatus.Text = L("Could not paste moments: {0}", L(e.Message)); }
    }

    void DeleteSelectedMoments()
    {
        if (!CanEditMoments() || _selectedMoments.Count == 0) return;
        try { SetMoments(SpecialMomentEditor.Delete(_moments, _selectedMoments), record: true); }
        catch (InvalidOperationException e) { _momentStatus.Text = L("Could not delete the special moment: {0}", L(e.Message)); }
    }

    void UpdateMomentControls()
    {
        _selectedMoments.IntersectWith(_moments.Select(moment => moment.Id));
        if (_momentAnchor is not null && _moments.All(moment => moment.Id != _momentAnchor)) _momentAnchor = null;
        if (_copyMomentsButton is not null) _copyMomentsButton.IsEnabled = CanEditMoments() && _selectedMoments.Count > 0;
        if (_deleteMomentsButton is not null) _deleteMomentsButton.IsEnabled = CanEditMoments() && _selectedMoments.Count > 0;
        if (_saveSongButton is not null) _saveSongButton.IsEnabled = _snapshot is not null
            && !_processing && !_analysing && !_leaving && RequiresDirtyPrompt();
        if (_data?.MomentError is not null) return;
        _momentStatus.Text = !SpecialMomentEditor.Same(_moments, _confirmedMoments)
            ? L("Unsaved special moment changes. Press Ctrl+S to save.")
            : L("{0} special moments. They apply on the next song load and sharing follows the song's section scope.",
                _moments.Length);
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
        if (!_closed && !_leaving) _back?.Focus(FocusState.Programmatic);
        if (name is null || _closed || _processing || _leaving) return;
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
        if (_data is not { Snapshot: not null } data || _state is not { } state || _analysing || _processing || _leaving) return;
        if (LightingDraftBlocksForm()) return;
        try { Submit(action(state, data, _selected.Order().ToArray())); }
        catch (InvalidOperationException e) { _editStatus.Text = L("Could not edit sections: {0}", L(e.Message)); }
    }

    void Submit(SongFormState next, bool record = true)
    {
        if (_state is not { } current || _snapshot is null || _processing || (_leaving && !_analysing)) return;
        if (LightingDraftBlocksForm()) return;
        if (_workspace != model.Workspace)
        {
            _editStatus.Text = L("The workspace changed. Return to songs and open this track again.");
            return;
        }
        if (current.Edits.SequenceEqual(next.Edits) && current.Labels.SequenceEqual(next.Labels)) return;
        var moments = ReanchorMoments(next.Sections, _moments, _data?.Duration ?? 0);
        if (record)
        {
            _undo.Push(new(current, SpecialMomentEditor.Same(_moments, moments) ? null : _moments.ToArray()));
            _redo.Clear();
        }
        _state = next;
        _moments = moments;
        _selected.Clear();
        _anchor = -1;
        UpdateScope();
        RefreshLightingPanel();
        Draw();
        if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
    }

    void Undo()
    {
        if (_lightingDraft?.Dirty == true || !_undo.TryPop(out var previous)) return;
        if (previous.Form is { } form && _state is { } current)
        {
            _redo.Push(new(current, previous.Moments is null ? null : _moments.ToArray()));
            Submit(form, record: false);
        }
        if (previous.Moments is { } moments)
        {
            if (previous.Form is null) _redo.Push(new(null, _moments.ToArray()));
            _moments = moments;
            UpdateMomentControls();
            Draw();
        }
    }

    void Redo()
    {
        if (_lightingDraft?.Dirty == true || !_redo.TryPop(out var next)) return;
        if (next.Form is { } form && _state is { } current)
        {
            _undo.Push(new(current, next.Moments is null ? null : _moments.ToArray()));
            Submit(form, record: false);
        }
        if (next.Moments is { } moments)
        {
            if (next.Form is null) _undo.Push(new(null, _moments.ToArray()));
            _moments = moments;
            UpdateMomentControls();
            Draw();
        }
    }

    void UpdateScope()
    {
        UpdateMomentControls();
        if (_scopeButton is null) return;
        var independent = _snapshot?.Saved?.Scope == "copy";
        _scopeButton.Content = independent ? L("Use shared sections…") : L("Make this copy independent");
        _scopeButton.IsEnabled = _snapshot is not null && !_processing && !_analysing && !_leaving && _lightingDraft?.Dirty != true;
        if (_recoverButton is not null)
            _recoverButton.IsEnabled = _snapshot is not null && !independent && !_processing && !_analysing && !_leaving
                && _lightingDraft?.Dirty != true;
        if (_generateButton is not null)
            _generateButton.IsEnabled = _snapshot is not null && _data?.Form == "ready"
                && !_processing && !_analysing && !_leaving && !_lightingLoading && _lightingDraft?.Dirty != true;
        _scopeStatus.Text = _snapshot is null ? "" : independent
            ? L("This file has its own choices, separate from identical copies.")
            : L("Section edits are shared with identical copies.");
        _scopeButton.Tooltip(independent
            ? L("Return to the shared sections, discarding this copy's independent edits.")
            : L("Independent edits stay at this file location; moving or renaming the file will stop using them."));
    }

    async Task GenerateLighting()
    {
        if (_processing || _analysing || _leaving || _workspace is not { } workspace
            || _snapshot is not { } snapshot || _state is not { } draft || _confirmed is not { } confirmed
            || _data?.Form != "ready" || _lightingDraft?.Dirty == true) return;
        if (_genre.Dirty || !SongFormEditor.SameEdits(draft, confirmed))
        {
            _editStatus.Text = L("Save or undo your song changes before generating lighting.");
            return;
        }
        if (workspace != model.Workspace || EditingSelection.Rig.Length == 0 || EditingSelection.Set.Length == 0)
        {
            _editStatus.Text = L("Choose a set and rig before generating lighting.");
            return;
        }
        if (!model.BeginLightingPreparation())
        {
            _editStatus.Text = L("Stop the show and song preparation before generating lighting.");
            return;
        }
        _generating = _processing = true;
        _genre.Control.IsEnabled = false;
        UpdateScope();
        var activity = model.BeginSongActivity(L("Preparing song lighting…"));
        var started = false;
        try
        {
            var selection = EditingSelection;
            var opened = await SongLighting.Inspect(workspace, path, snapshot, selection, _cancellation.Token);
            if (_closed) return;
            if (_timeline.XamlRoot is not { } root) throw new InvalidOperationException(L("Could not open the confirmation dialog."));
            var settings = await SongLightingDialog.Show(root, opened.RigLabel, opened.Revision is null ? 0 : 1, opened.Settings);
            if (settings is null || _closed) return;
            if (workspace != model.Workspace || selection != EditingSelection
                || model.EngineRunning || model.Feed.State == FeedState.Connected || model.SongAnalysis.IsRunning)
                throw new InvalidOperationException(L("The show, set, rig or workspace changed. Try again."));
            started = true;
            _editStatus.Text = L("Generating lighting…");
            using var stop = new CancellationTokenSource();
            var progress = new SongPreparationDialog(root, L("Generating lighting…"), [path], stop.Cancel, betweenSongs: true);
            await progress.Run(async view =>
            {
                view.Start(path, L("Generating lighting…"));
                var result = await SongLighting.Generate(workspace, path, snapshot, confirmed.Sections, selection, opened,
                    settings with { Environment = model.EngineEnvironment });
                view.Set(path, SongAnalysisState.Complete, "");
                return result;
            });
            if (!_closed)
                _editStatus.Text = L("Lighting saved.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            if (_closed) CrashLog.Write("Amadeus DMX", e, "preparing song lighting");
            else _editStatus.Text = started
                ? L("Lighting preparation could not be confirmed. Reopen this dialog to check whether it saved: {0}", e.Message)
                : L("Could not prepare song lighting: {0}", e.Message);
        }
        finally
        {
            model.EndSongActivity(activity);
            model.EndLightingPreparation();
            _generating = _processing = false;
            if (_closed) { _cancellation.Cancel(); _cancellation.Dispose(); }
            else
            {
                _genre.Control.IsEnabled = !_genreLoading;
                UpdateScope();
                if (started) InvalidateLighting();
                else RefreshLightingPanel();
                if (_lightingReloadRequested) _ = LoadLighting();
                if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
            }
        }
    }

    bool LightingDraftBlocksForm()
    {
        if (_lightingDraft?.Dirty != true) return false;
        _editStatus.Text = L("Save or undo your lighting changes before editing song sections.");
        return true;
    }

    void LightingChanged()
    {
        foreach (var (index, button) in _sectionButtons)
        {
            button.BorderBrush = SectionBorder(index);
            button.BorderThickness = SectionBorderThickness(index);
            if ((_state?.Sections ?? _data?.Sections) is { } sections && index < sections.Length)
            {
                var section = sections[index];
                var description = section.Label is null ? SectionName(section.Name)
                    : L("{0} — {1}", section.Label, SectionName(section.Name));
                if (MissingLighting(index)) description = L("{0} — blank lighting choices", description);
                if (section.Manual) description = L("{0} (manual)", description);
                button.Tooltip(description);
                Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, description);
            }
        }
        _genre.Control.IsEnabled = !_genreLoading && !_processing && _lightingDraft?.Dirty != true;
        UpdateScope();
        _lightingPanel?.UpdateButtons();
        if (_lightingDraft?.Dirty != true && _lightingSelection is { } selection
            && (selection != EditingSelection || _workspace != model.Workspace))
            InvalidateLighting();
        if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
    }

    bool MissingLighting(int index) => _lightingDraft is { } draft && index < draft.Data.Sections.Length
        && draft.MissingFields(index).Length > 0;
    Brush SectionBorder(int index) => MissingLighting(index) ? Tint.Brush(Tint.Red)
        : _selected.Contains(index) ? Tint.Brush(Tint.White) : ShowUI.Ink(0.5);
    Thickness SectionBorderThickness(int index) => _selected.Contains(index) || MissingLighting(index)
        ? new Thickness(2) : new Thickness(0, 0, 1, 0);

    async Task ChooseFillSettings()
    {
        if (_processing || _lightingDraft is not { } draft || _timeline.XamlRoot is not { } root) return;
        var answer = await SongLightingDialog.ChooseSettings(root, _fillSettings ?? draft.Data.Settings, fill: true);
        if (answer is { } chosen) _fillSettings = chosen.Settings;
    }

    async Task FillLighting(bool rules, string[] fields)
    {
        if (_processing || _analysing || _leaving || _lightingDraft is not { } draft
            || _snapshot is not { } snapshot || _lightingSelection is not { } selection
            || _workspace is not { } workspace || _timeline.XamlRoot is not { } root || fields.Length == 0) return;
        var sections = _selected.Order().ToArray();
        if (sections.Length == 0 || workspace != model.Workspace
            || selection != EditingSelection) return;
        if (!rules && !await Dialogs.Confirm(root, L("Fill with director"),
            L("Uses OpenAI and your current choices as guidance. Requires a key and connection; API charges may apply."),
            L("Fill with director"))) return;
        if (!model.BeginLightingPreparation())
        {
            _editStatus.Text = L("Stop the show and song preparation before generating lighting.");
            return;
        }
        _processing = true;
        var activity = model.BeginSongActivity(L("Filling selected lighting…"));
        UpdateScope();
        RefreshLightingPanel();
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(_cancellation.Token);
        try
        {
            var progress = new SongPreparationDialog(root, L("Filling selected lighting…"), [path], cancellation.Cancel);
            var operations = await progress.Run(async view =>
            {
                view.Start(path, L("Filling selected lighting…"));
                var result = await SongLighting.Fill(workspace, path, snapshot, selection, draft.Data, sections, fields,
                    draft.Operations(), (_fillSettings ?? draft.Data.Settings) with { Environment = model.EngineEnvironment },
                    rules, cancellation.Token);
                view.Set(path, SongAnalysisState.Complete, L("Review your changes and choose Save lighting."));
                return result;
            });
            if (_closed || workspace != model.Workspace || selection != EditingSelection)
                throw new InvalidOperationException(L("The show, set, rig or workspace changed. Try again."));
            draft.Apply(operations);
            _editStatus.Text = L("Selected lighting filled. Review it and choose Save lighting.");
            Draw();
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            if (!_closed) _editStatus.Text = L("Lighting fill cancelled; your changes are still open.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed) _editStatus.Text = L("Could not fill lighting; your changes are still open: {0}", e.Message);
            else CrashLog.Write("Amadeus DMX", e, "filling section lighting");
        }
        finally
        {
            model.EndSongActivity(activity);
            model.EndLightingPreparation();
            _processing = false;
            if (!_closed) { UpdateScope(); RefreshLightingPanel(); }
            if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    async Task ChangeLightingSettings()
    {
        if (_processing || _analysing || _leaving || _lightingDraft is not { Dirty: false } draft
            || _snapshot is not { } snapshot || _lightingSelection is not { } selection
            || _workspace is not { } workspace || _timeline.XamlRoot is not { } root || _confirmed is not { } confirmed) return;
        var answer = await SongLightingDialog.ChooseSettings(root, draft.Data.Settings, fill: false);
        if (answer is not { } chosen || _closed) return;
        var settings = chosen.Settings;
        if (chosen.Regenerate)
        {
            var generated = await SongLightingDialog.Show(root, draft.Data.RigLabel, 1, settings);
            if (generated is null || _closed) return;
            settings = generated;
        }
        if (workspace != model.Workspace || selection != EditingSelection
            || !model.BeginLightingPreparation())
        {
            _editStatus.Text = L("The show, set, rig or workspace changed. Try again.");
            return;
        }
        _processing = true;
        var activity = model.BeginSongActivity(L("Saving show settings…"));
        UpdateScope();
        RefreshLightingPanel();
        try
        {
            if (chosen.Regenerate)
            {
                var opened = new SongLightingInfo(true, draft.Data.Rig, draft.Data.RigLabel, path,
                    draft.Data.Revision, draft.Data.Settings);
                using var stop = new CancellationTokenSource();
                var progress = new SongPreparationDialog(root, L("Generating lighting…"), [path], stop.Cancel, betweenSongs: true);
                await progress.Run(async view =>
                {
                    view.Start(path, L("Generating lighting…"));
                    var result = await SongLighting.Generate(workspace, path, snapshot, confirmed.Sections, selection, opened,
                        settings with { Environment = model.EngineEnvironment });
                    view.Set(path, SongAnalysisState.Complete, "");
                    return result;
                });
            }
            else
                await SongLighting.KeepSettings(workspace, path, snapshot, selection, draft.Data, settings);
            _editStatus.Text = chosen.Regenerate ? L("Lighting saved.") : L("Show settings saved; lighting kept.");
            InvalidateLighting();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed) _editStatus.Text = L("Could not change show settings; reopen to check the saved version: {0}", e.Message);
            else CrashLog.Write("Amadeus DMX", e, "saving show settings");
        }
        finally
        {
            model.EndSongActivity(activity);
            model.EndLightingPreparation();
            _processing = false;
            if (!_closed) { UpdateScope(); RefreshLightingPanel(); if (_lightingReloadRequested) _ = LoadLighting(); }
            if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    async Task DiscardLighting()
    {
        if (_processing || _analysing || _leaving || _lightingDraft?.Dirty != true || _timeline.XamlRoot is not { } root) return;
        if (!await Dialogs.Confirm(root, L("Discard lighting changes?"),
            L("Your unsaved section lighting changes will be lost."), L("Discard changes"), destructive: true)) return;
        _lightingDraft.Discard();
        _genre.Control.IsEnabled = !_genreLoading;
        UpdateScope();
        InvalidateLighting();
        if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
    }

    void LightingModelChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(AppModel.Workspace))
            InvalidateLighting();
        else if (e.PropertyName == nameof(AppModel.EngineRunning))
        {
            if (model.EngineRunning && !CanAccessLighting)
            {
                _lightingLoadCancellation?.Cancel();
                _lightingStatus = L("Stop the show and song preparation before generating lighting.");
            }
            else if (_lightingDraft is null && !_processing) InvalidateLighting();
            RefreshLightingPanel();
        }
    }

    void LightingFeedChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName != nameof(LiveFeed.State)) return;
        if (model.Feed.State == FeedState.Connected && !CanAccessLighting)
        {
            _lightingLoadCancellation?.Cancel();
            _lightingStatus = L("Stop the show and song preparation before generating lighting.");
        }
        else if (_lightingDraft is null && !_processing) InvalidateLighting();
        RefreshLightingPanel();
    }

    void LightingTargetChanged(object? sender, System.ComponentModel.PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(SongLightingTarget.Selection)) InvalidateLighting();
    }

    void InvalidateLighting()
    {
        _lightingLoadVersion++;
        _lightingLoadCancellation?.Cancel();
        if (_lightingDraft?.Dirty == true)
        {
            _lightingStatus = L("The set or rig changed. Return to the original selection to save your lighting changes.");
            RefreshLightingPanel();
            return;
        }
        _lightingDraft = null;
        _lightingSelection = null;
        _lightingReloadRequested = true;
        _lightingStatus = L("Opening section lighting…");
        RefreshLightingPanel();
        _ = LoadLighting();
    }

    void RefreshLightingPanel()
    {
        if (_lightingPanel is null) return;
        var rigMatches = _lightingSelection is { } selection
            && selection == EditingSelection && _workspace == model.Workspace;
        var formDirty = _genre.Dirty || _state is { } state && _confirmed is { } saved
            && !SongFormEditor.SameEdits(state, saved);
        var enabled = _lightingDraft is not null && rigMatches && !formDirty && !_processing && !_analysing && !_leaving
            && CanAccessLighting && !model.SongAnalysis.IsRunning;
        var message = _lightingDraft?.Dirty == true && !rigMatches
            ? L("The set or rig changed. Return to the original selection to save your lighting changes.")
            : formDirty ? L("Save or undo your song changes before editing lighting.")
            : _lightingDraft is not null && (model.EngineRunning || model.Feed.State == FeedState.Connected)
                ? CanAccessLighting
                    ? L("You can edit and save this rig's prepared lighting without changing the active show. Generation and director fills require stopping the show.")
                    : L("Stop the show before editing its lighting, or choose another set and rig.")
            : _lightingDraft?.Data.Settings.Ambience == "on"
                ? L("Ambience controls colour, fog and fixture Off here. Its slow choreography stays automatic; director fills are unavailable.")
            : _lightingDraft is not null ? L("Changes are saved only when you choose Save lighting. The saved show plays in performance.")
            : _lightingStatus;
        if (_lightingDraft is { Data.Review.Length: > 0 } reviewed)
            message += " " + L("Review saved lighting: {0} changed. Your choices are preserved.",
                string.Join(", ", reviewed.Data.Review.Select(input => input switch
                {
                    "analysis" => L("Analysis"), "beatgrid" => L("Beatgrid"), "rig" => L("Rig"),
                    "application" => L("Version"), "sections" => L("Sections"), _ => input,
                })));
        if (_lightingDraft?.Data.Review.Contains("sections") == true)
            message += " " + L("Review remapped lighting: timing takes priority over section names, merges keep the first section's choices, and earlier lighting is available in history.");
        var selected = _lightingDraft is null || formDirty ? []
            : _selected.Where(index => index >= 0 && index < _lightingDraft.Data.Sections.Length).Order().ToArray();
        _lightingPanel.Show(_lightingDraft, selected, message, enabled,
            _snapshot is not null && _data?.Form == "ready" && !_processing && !_analysing && !_leaving
            && !_lightingLoading && !model.EngineRunning && model.Feed.State != FeedState.Connected,
            !_processing && !_analysing && !_leaving,
            _lightingDraft is null && !_lightingLoading && !_processing && !_analysing && !_leaving,
            !model.EngineRunning && model.Feed.State != FeedState.Connected);
    }

    async Task LoadLighting()
    {
        if (_closed || !_lightingReloadRequested || _lightingLoading || _processing || _lightingDraft?.Dirty == true) return;
        if (_workspace is not { } workspace || _snapshot is not { } snapshot || _confirmed is not { } confirmed
            || _data?.Form != "ready")
        {
            _lightingReloadRequested = false;
            _lightingStatus = L("Prepare this song's audio before editing lighting.");
            RefreshLightingPanel();
            return;
        }
        if (workspace != model.Workspace || EditingSelection.Rig.Length == 0 || EditingSelection.Set.Length == 0)
        {
            _lightingReloadRequested = false;
            _lightingStatus = L("Choose a set and rig before generating lighting.");
            RefreshLightingPanel();
            return;
        }
        if (!model.BeginLightingPreparation(EditingSelection))
        {
            _lightingReloadRequested = false;
            _lightingStatus = CanAccessLighting
                ? L("Stop the show and song preparation before generating lighting.")
                : L("Stop the show before editing its lighting, or choose another set and rig.");
            RefreshLightingPanel();
            return;
        }
        _lightingReloadRequested = false;
        _lightingLoading = true;
        var version = _lightingLoadVersion;
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(_cancellation.Token);
        _lightingLoadCancellation = cancellation;
        var selection = EditingSelection;
        var activity = model.BeginSongActivity(L("Opening section lighting…"));
        UpdateScope();
        RefreshLightingPanel();
        try
        {
            var opened = await SongLighting.OpenEditor(workspace, path, snapshot, selection, confirmed.Sections.Length, cancellation.Token);
            if (_closed || cancellation.IsCancellationRequested || version != _lightingLoadVersion) return;
            _lightingDraft = new SongLightingDraft(opened);
            _lightingSelection = selection;
            _lightingStatus = "";
            Draw();
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed && version == _lightingLoadVersion)
                _lightingStatus = L("Could not open section lighting: {0}", e.Message);
        }
        finally
        {
            model.EndSongActivity(activity);
            model.EndLightingPreparation();
            _lightingLoadCancellation = null;
            _lightingLoading = false;
            if (!_closed) { UpdateScope(); RefreshLightingPanel(); }
            if (!_closed && _lightingReloadRequested) _ = LoadLighting();
            if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    async Task RecoverLighting()
    {
        if (_processing || _analysing || _leaving || _workspace is not { } workspace
            || _snapshot is not { } snapshot || _state is not { } draft || _confirmed is not { } confirmed
            || _data?.Form != "ready" || _lightingDraft?.Dirty == true) return;
        if (_genre.Dirty || !SongFormEditor.SameEdits(draft, confirmed))
        {
            _editStatus.Text = L("Save or undo your song changes before recovering lighting.");
            return;
        }
        if (workspace != model.Workspace || EditingSelection.Rig.Length == 0 || EditingSelection.Set.Length == 0)
        {
            _editStatus.Text = L("Choose a set and rig before generating lighting.");
            return;
        }
        if (!model.BeginLightingPreparation())
        {
            _editStatus.Text = L("Stop the show and song preparation before generating lighting.");
            return;
        }
        _generating = _processing = true;
        _genre.Control.IsEnabled = false;
        UpdateScope();
        var activity = model.BeginSongActivity(L("Finding previous lighting…"));
        var started = false;
        try
        {
            var selection = EditingSelection;
            var history = await SongLighting.History(workspace, path, snapshot, selection, _cancellation.Token);
            if (_closed) return;
            if (history.Versions.Length == 0)
            {
                _editStatus.Text = L("There are no previous lighting versions for this song and rig.");
                return;
            }
            if (_timeline.XamlRoot is not { } root) throw new InvalidOperationException(L("Could not open the confirmation dialog."));
            var choices = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch };
            for (var i = 0; i < history.Versions.Length; i++)
            {
                var version = history.Versions[i];
                choices.Items.Add(new ComboBoxItem
                {
                    Content = L("Version {0}: intensity {1}, movement {2}, sequencing {3}, ambience {4}; {5} manually edited sections",
                        i + 1, version.Settings.Intensity,
                        version.Settings.Movement switch { "flowing" => L("Flowing"), "beat" => L("Beat"), _ => L("Auto") },
                        version.Settings.Sequencing == "boost" ? L("Boost") : L("Auto"),
                        version.Settings.Ambience == "on" ? L("On") : L("Off"), version.ManualSections),
                    Tag = version,
                });
            }
            var content = UI.VStack(8,
                UI.Text(L("Set and rig: {0}", history.RigLabel), Font.Callout).Wrap(),
                UI.Text(history.Fingerprint is null
                    ? L("Restoring replaces the current lighting show, which is kept in version history.")
                    : L("The current lighting show is damaged. Restoring keeps the damaged data separately."), Font.Callout).Wrap(),
                UI.Text(L("Versions are newest first. An older version may need review if the song or rig changed."), Font.Caption).Secondary().Wrap(),
                choices);
            var dialog = new ContentDialog
            {
                XamlRoot = root, Title = L("Recover previous lighting"), Content = content,
                PrimaryButtonText = L("Restore version"), CloseButtonText = L("Cancel"),
                IsPrimaryButtonEnabled = false, DefaultButton = ContentDialogButton.Close,
            };
            choices.SelectionChanged += (_, _) => dialog.IsPrimaryButtonEnabled = choices.SelectedItem is ComboBoxItem;
            if (await Dialogs.Show(dialog) != ContentDialogResult.Primary
                || choices.SelectedItem is not ComboBoxItem { Tag: SongLightingVersion selected } || _closed) return;
            if (workspace != model.Workspace || selection != EditingSelection
                || model.EngineRunning || model.Feed.State == FeedState.Connected || model.SongAnalysis.IsRunning)
                throw new InvalidOperationException(L("The show, set, rig or workspace changed. Try again."));
            started = true;
            _editStatus.Text = L("Restoring previous lighting…");
            await SongLighting.Restore(workspace, path, snapshot, selection, history, selected.Revision);
            if (!_closed) _editStatus.Text = L("Previous lighting restored. Review it before performance.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            if (_closed) CrashLog.Write("Amadeus DMX", e, "recovering song lighting");
            else _editStatus.Text = started
                ? L("Lighting recovery could not be confirmed. Reopen recovery to check: {0}", e.Message)
                : L("Could not recover lighting: {0}", e.Message);
        }
        finally
        {
            model.EndSongActivity(activity);
            model.EndLightingPreparation();
            _generating = _processing = false;
            if (_closed) { _cancellation.Cancel(); _cancellation.Dispose(); }
            else
            {
                _genre.Control.IsEnabled = !_genreLoading;
                UpdateScope();
                if (started) InvalidateLighting();
                else RefreshLightingPanel();
                if (_lightingReloadRequested) _ = LoadLighting();
                if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
            }
        }
    }

    async Task CopyLighting()
    {
        if (_processing || _analysing || _leaving || _lightingDraft is not null || _workspace is not { } workspace
            || _snapshot is not { } snapshot || _timeline.XamlRoot is not { } root
            || _state is not { } draft || _confirmed is not { } confirmed) return;
        if (_genre.Dirty || !SongFormEditor.SameEdits(draft, confirmed))
        {
            _editStatus.Text = L("Save or undo your song changes before editing lighting.");
            return;
        }
        if (!model.BeginLightingPreparation()) return;
        var selection = EditingSelection;
        _processing = true;
        UpdateScope();
        RefreshLightingPanel();
        try
        {
            var candidates = await SongLighting.RigCopies(workspace, path, snapshot, selection, _cancellation.Token);
            var choices = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(choices, L("Source lighting set and rig"));
            foreach (var candidate in candidates)
                choices.Items.Add(new ComboBoxItem
                {
                    Content = candidate.Error.Length == 0 ? candidate.Label : $"{candidate.Label} — {candidate.Error}",
                    Tag = candidate, IsEnabled = candidate.Error.Length == 0,
                });
            var review = UI.Text("", Font.Callout).Foreground(Tint.Orange).Wrap();
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetLiveSetting(review,
                Microsoft.UI.Xaml.Automation.Peers.AutomationLiveSetting.Polite);
            var dialog = new ContentDialog
            {
                XamlRoot = root, Title = L("Copy lighting from another rig"),
                Content = UI.VStack(8, UI.Text(L("Choose the source set and rig. The original stays unchanged and an existing destination show is never replaced. Review the copied lighting for this venue."), Font.Callout).Wrap(), choices, review),
                PrimaryButtonText = L("Copy lighting"), CloseButtonText = L("Cancel"), IsPrimaryButtonEnabled = false,
            };
            choices.SelectionChanged += (_, _) =>
            {
                dialog.IsPrimaryButtonEnabled = choices.SelectedItem is ComboBoxItem { IsEnabled: true };
                review.Text = choices.SelectedItem is ComboBoxItem { Tag: SongLighting.RigCopy source }
                    && source.Review.Length > 0
                    ? L("This copy adapts these choices to the destination. Unsupported manual choices remain in the original: {0}",
                        string.Join(", ", source.Review.Select(field => field == "form" ? L("Sections")
                            : SongLightingPanel.FieldName(field)))) : "";
            };
            if (candidates.Length == 0) _editStatus.Text = L("No saved lighting was found on another rig.");
            if (candidates.Length == 0 || await Dialogs.Show(dialog) != ContentDialogResult.Primary
                || choices.SelectedItem is not ComboBoxItem { Tag: SongLighting.RigCopy source }) return;
            if (workspace != model.Workspace || selection != EditingSelection)
                throw new InvalidOperationException(L("The show, set, rig or workspace changed. Try again."));
            await SongLighting.CopyRig(workspace, path, snapshot, selection, source, _cancellation.Token);
            _editStatus.Text = L("Lighting copied. Review it for this venue before performing.");
            InvalidateLighting();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            if (_closed) CrashLog.Write("Amadeus DMX", e, "copying lighting between rigs");
            else _editStatus.Text = L("Could not copy lighting. Existing shows are unchanged; if the worker stopped, check the destination before retrying: {0}", e.Message);
        }
        finally
        {
            model.EndLightingPreparation();
            _processing = false;
            if (!_closed) { UpdateScope(); RefreshLightingPanel(); if (_lightingReloadRequested) _ = LoadLighting(); }
        }
    }

    async Task<bool> ChangeScope()
    {
        if (_scopeTask is { } existing) return await existing;
        if (_processing || _analysing || _leaving || _snapshot is null || _state is null || _confirmed is null
            || _lightingDraft?.Dirty == true) return false;
        if (!SpecialMomentEditor.Same(_moments, _confirmedMoments))
        {
            _momentStatus.Text = L("Save or undo special moment changes before changing section sharing.");
            return false;
        }
        var task = ChangeScopeCore();
        _scopeTask = task;
        try { return await task; }
        finally { if (ReferenceEquals(_scopeTask, task)) _scopeTask = null; }
    }

    async Task<bool> ChangeScopeCore()
    {
        if (_workspace is not { } workspace || _snapshot is not { } snapshot || _state is not { } draft
            || _confirmed is not { } confirmed || _data is null) return false;
        var target = snapshot.Saved?.Scope == "copy" ? "shared" : "copy";
        var dirty = !SongFormEditor.SameEdits(draft, confirmed);
        if (target == "shared" && dirty)
        {
            _editStatus.Text = L("Save or undo your section changes before using shared sections.");
            return false;
        }
        if (_genre.Dirty)
        {
            _editStatus.Text = L("Save your genre change before changing section sharing.");
            return false;
        }
        _processing = true;
        _genre.Control.IsEnabled = false;
        UpdateScope();
        var attempted = false;
        var released = false;
        var position = TimeSpan.Zero;
        int? activity = null;
        try
        {
            if (target == "shared")
            {
                if (_timeline.XamlRoot is not { } root)
                    throw new InvalidOperationException(L("Could not open the confirmation dialog."));
                if (!await Dialogs.Confirm(root, L("Use shared sections?"),
                    L("This discards this file's own choices. It will use the shared choices, or automatic ones if none exist."),
                    L("Use shared sections"), destructive: true)) return false;
            }
            if (workspace != model.Workspace)
                throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
            attempted = true;
            activity = model.BeginSongActivity(L("Saving section sharing…"));
            // The file's ID is rewritten, which needs playback to let go of it.
            if (_player is { Source: MediaSource source } playing)
            {
                position = playing.PlaybackSession.Position;
                playing.Pause();
                playing.Source = null;
                source.Dispose();
                released = true;
            }
            var result = await SongPreview.ChangeScope(workspace, path, snapshot, confirmed.Sections, target, _cancellation.Token);
            _snapshot = snapshot with { Content = result.Content ?? snapshot.Content, Saved = result.Saved };
            _data = _data with { Snapshot = _snapshot, Moments = result.Moments, MomentRevision = result.MomentRevision };
            _moments = _confirmedMoments = result.Moments?.ToArray() ?? [];
            _momentStatus.Text = L("{0} special moments. They apply on the next song load and sharing follows the song's section scope.",
                _moments.Length);
            _genre.Placeholder(L("Genre…"));
            _confirmed = new SongFormState(result.Sections, result.Saved?.Edits.Sections ?? [],
                result.Saved?.Edits.Labels ?? []);
            if (!dirty || target == "shared") _state = _confirmed;
            UpdateMomentControls();
            if (target == "shared")
            {
                _selected.Clear(); _anchor = -1; _undo.Clear(); _redo.Clear();
                if (_openMenu is { } menu)
                {
                    foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = false;
                    _redrawAfterMenu = true;
                }
                else if (!_closed) Draw();
            }
            _editStatus.Text = target == "shared"
                ? L("This file now uses shared sections. The change applies when the song next loads.")
                : dirty
                    ? L("This copy is independent. Press Ctrl+S to save your section changes.")
                    : L("This copy is independent. The change applies when the song next loads.");
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            if (_closed) CrashLog.Write("Amadeus DMX", e, "changing song section sharing");
            else if (attempted)
            {
                _snapshot = null;
                _editStatus.Text = L("Section sharing could not be confirmed. Reopen the song; unsaved section changes cannot be saved: {0}", e.Message);
            }
            else _editStatus.Text = L("Could not change section sharing: {0}", e.Message);
            return false;
        }
        finally
        {
            if (activity is { } id) model.EndSongActivity(id);
            _processing = false;
            if (!_closed)
            {
                if (released && _player is { } player && _data is { } data)
                {
                    try
                    {
                        player.Source = MediaSource.CreateFromUri(new Uri(data.Source));
                        player.PlaybackSession.Position = position;
                    }
                    catch (Exception e) when (e is ArgumentException or UriFormatException or IOException or COMException)
                    {
                        _playbackError.Text = L("Could not play this song: {0}", e.Message);
                    }
                }
                _genre.Control.IsEnabled = !_genreLoading;
                UpdateScope();
                _ = LoadGenre();
                if (attempted) InvalidateLighting();
                else RefreshLightingPanel();
                if (_lightingReloadRequested) _ = LoadLighting();
                if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
            }
            else { _cancellation.Cancel(); _cancellation.Dispose(); }
        }
    }

    async Task<bool> RecoverCopy()
    {
        if (_scopeTask is { } existing) return await existing;
        if (_processing || _analysing || _leaving || _snapshot is null || _state is null || _confirmed is null
            || _lightingDraft?.Dirty == true) return false;
        if (!SpecialMomentEditor.Same(_moments, _confirmedMoments))
        {
            _momentStatus.Text = L("Save or undo special moment changes before recovering copy edits.");
            return false;
        }
        var task = RecoverCopyCore();
        _scopeTask = task;
        try { return await task; }
        finally { if (ReferenceEquals(_scopeTask, task)) _scopeTask = null; }
    }

    async Task<bool> RecoverCopyCore()
    {
        if (_workspace is not { } workspace || _snapshot is not { } snapshot || _state is not { } draft
            || _confirmed is not { } confirmed || _data is null || snapshot.Saved?.Scope == "copy") return false;
        if (_lightingDraft?.Dirty == true || _genre.Dirty || !SongFormEditor.SameEdits(draft, confirmed))
        {
            _editStatus.Text = L("Save or undo your section changes before recovering copy edits.");
            return false;
        }
        _processing = true;
        _genre.Control.IsEnabled = false;
        UpdateScope();
        var attempted = false;
        int? activity = null;
        try
        {
            if (workspace != model.Workspace)
                throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
            activity = model.BeginSongActivity(L("Finding copy edits…"));
            var matches = await SongPreview.FindRecoveryCandidates(workspace, path, snapshot, _cancellation.Token);
            model.EndSongActivity(activity.Value);
            activity = null;
            if (_timeline.XamlRoot is not { } root)
                throw new InvalidOperationException(L("Could not open the confirmation dialog."));
            var choices = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch, MaxWidth = 640 };
            foreach (var candidate in matches.Candidates)
                choices.Items.Add(new ComboBoxItem { Content = UI.Text(candidate.Location, Font.Caption).Wrap(), Tag = candidate });
            var description = matches.Candidates.Length == 0
                ? L("No independent edits were found for a byte-identical song.")
                : L("Choose the original location. The selected edits will become independent at this location; shared edits and the original record will not change.");
            var content = UI.VStack(8, UI.Text(description, Font.Callout).Wrap(), choices);
            var recoverLighting = new CheckBox { Content = L("Also recover this location's lighting shows"), IsEnabled = false };
            var lightingNote = UI.Text("", Font.Caption).Secondary().Wrap();
            content.Children.Add(recoverLighting);
            content.Children.Add(lightingNote);
            if (matches.Unreadable > 0)
                content.Children.Add(UI.Text(L("{0} saved edit records could not be read. Some matches may be missing.", matches.Unreadable), Font.Caption).Wrap());
            var dialog = new ContentDialog
            {
                XamlRoot = root, Title = L("Recover copy edits"), Content = content,
                PrimaryButtonText = L("Recover edits"), CloseButtonText = L("Cancel"),
                IsPrimaryButtonEnabled = false,
            };
            choices.SelectionChanged += (_, _) =>
            {
                dialog.IsPrimaryButtonEnabled = choices.SelectedItem is ComboBoxItem;
                var selected = (choices.SelectedItem as ComboBoxItem)?.Tag as SongRecoveryCandidate;
                recoverLighting.IsChecked = false;
                recoverLighting.IsEnabled = selected?.LightingRevisions.Count > 0;
                lightingNote.Text = selected?.LightingError ?? "";
            };
            if (await Dialogs.Show(dialog) != ContentDialogResult.Primary
                || choices.SelectedItem is not ComboBoxItem { Tag: SongRecoveryCandidate selected }) return false;
            if (workspace != model.Workspace)
                throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
            attempted = true;
            activity = model.BeginSongActivity(L("Recovering copy edits…"));
            var result = await SongPreview.RecoverCopy(workspace, path, snapshot, confirmed.Sections, selected, _cancellation.Token);
            _snapshot = snapshot with { Saved = result.Saved };
            _data = _data with { Snapshot = _snapshot, Moments = result.Moments, MomentRevision = result.MomentRevision };
            _moments = _confirmedMoments = result.Moments?.ToArray() ?? [];
            UpdateMomentControls();
            _confirmed = new SongFormState(result.Sections, result.Saved?.Edits.Sections ?? [],
                result.Saved?.Edits.Labels ?? []);
            _state = _confirmed;
            _selected.Clear(); _anchor = -1; _undo.Clear(); _redo.Clear();
            if (recoverLighting.IsChecked == true)
            {
                try
                {
                    await SongLighting.RecoverLocation(workspace, path, _snapshot, selected, _cancellation.Token);
                }
                catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                          or InvalidOperationException or JsonException or OperationCanceledException)
                {
                    _editStatus.Text = L("Section edits were recovered, but lighting recovery could not be confirmed. Original shows remain intact; check this copy before retrying: {0}", e.Message);
                    InvalidateLighting();
                    if (!_closed) Draw();
                    return false;
                }
            }
            if (_openMenu is { } menu)
            {
                foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = false;
                _redrawAfterMenu = true;
            }
            else if (!_closed) Draw();
            InvalidateLighting();
            _editStatus.Text = L("Copy edits recovered. The change applies when the song next loads.");
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            if (_closed) CrashLog.Write("Amadeus DMX", e, "recovering song section edits");
            else if (attempted)
            {
                _snapshot = null;
                _editStatus.Text = L("Recovery could not be confirmed. Reopen the song before editing: {0}", e.Message);
            }
            else _editStatus.Text = L("Could not find copy edits: {0}", e.Message);
            return false;
        }
        finally
        {
            if (activity is { } id) model.EndSongActivity(id);
            _processing = false;
            if (!_closed)
            {
                _genre.Control.IsEnabled = !_genreLoading;
                UpdateScope();
                if (attempted) InvalidateLighting();
                else RefreshLightingPanel();
                if (_lightingReloadRequested) _ = LoadLighting();
                if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
            }
            else { _cancellation.Cancel(); _cancellation.Dispose(); }
        }
    }

    async Task<bool> Save()
    {
        if (_saveTask is { } existing) return await existing;
        if (_scopeTask is { } changing && !await changing) return false;
        if (_saveTask is { } pending) return await pending;
        if (!RequiresDirtyPrompt()) return true;
        var task = SaveCore();
        _saveTask = task;
        try { return await task; }
        finally { if (ReferenceEquals(_saveTask, task)) _saveTask = null; }
    }

    async Task SaveWithDialog()
    {
        if (_saveDialogTask is { } existing) { await existing; return; }
        var task = SaveWithDialogCore();
        _saveDialogTask = task;
        try { await task; }
        finally { if (ReferenceEquals(_saveDialogTask, task)) _saveDialogTask = null; }
    }

    async Task SaveWithDialogCore()
    {
        if (_timeline.XamlRoot is not { } root)
        {
            _editStatus.Text = L("Could not open the save dialog.");
            return;
        }
        var opened = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var busy = true;
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = L("Saving…"),
            Content = UI.HStack(10, UI.Spinner(), UI.Text(L("Saving song changes…")).Wrap()),
        };
        dialog.Opened += (_, _) => opened.TrySetResult();
        dialog.Closing += (_, e) => { if (busy) e.Cancel = true; };
        try
        {
            var shown = Dialogs.Show(dialog);
            if (await Task.WhenAny(opened.Task, shown) == shown)
            {
                await shown;
                _editStatus.Text = L("Could not open the save dialog.");
                return;
            }
            bool saved;
            if (_data is null)
            {
                _editStatus.Text = L("Wait for the song to open before saving.");
                saved = false;
            }
            else saved = await Save();
            busy = false;
            dialog.Title = saved ? L("Saved") : L("Could not save song changes");
            dialog.Content = UI.Text(saved ? L("Your song changes are saved.") : _editStatus.Text).Wrap();
            dialog.CloseButtonText = L("Done");
            dialog.DefaultButton = ContentDialogButton.Close;
            await shown;
        }
        catch (Exception e) when (e is InvalidOperationException or COMException)
        {
            if (!_closed) _editStatus.Text = L("Could not open the save dialog: {0}", e.Message);
        }
    }

    async Task<bool> SaveCore()
    {
        if (model.Workspace is not { } workspace || _data is null)
        {
            _editStatus.Text = L("Wait for the song to open before saving.");
            return false;
        }
        _processing = true;
        _genre.Control.IsEnabled = false;
        UpdateScope();
        RefreshLightingPanel();
        var activity = model.BeginSongActivity(L("Saving song changes…"));
        var sectionsSaved = false;
        var momentsSaved = false;
        var formChanged = false;
        var songAttempted = false;
        var lightingAttempted = false;
        var lightingReserved = false;
        try
        {
            if (workspace != model.Workspace || _workspace != workspace)
                throw new InvalidOperationException(L("The workspace changed. Return to songs and open this track again."));
            if (_lightingDraft?.Dirty == true && (_genre.Dirty || _state is { } current && _confirmed is { } original
                && !SongFormEditor.SameEdits(current, original)))
                throw new InvalidOperationException(L("Save or undo your song changes before editing lighting."));
            if (_state is { } pending && _confirmed is { } previous && !SongFormEditor.SameEdits(pending, previous)
                && _snapshot is null)
                throw new InvalidOperationException(L("Reopen the song before saving section changes."));
            if (_data.MomentError is not null && _state is { } momentForm && _confirmed is { } savedForm
                && !SongFormEditor.SameEdits(momentForm, savedForm))
                throw new InvalidOperationException(L("Saved special moments could not be read. Reopen the song before changing its sections."));
            if (_data.MomentError is null && _state is { } validateForm)
                SpecialMomentEditor.Validate(_moments, validateForm.Sections, _data.Duration);
            if (_state is { } draft && _confirmed is { } confirmed && _snapshot is { } snapshot
                && !SongFormEditor.SameEdits(draft, confirmed))
            {
                formChanged = !draft.Sections.Select(section => (section.Start, section.End, section.Name))
                    .SequenceEqual(confirmed.Sections.Select(section => (section.Start, section.End, section.Name)));
                songAttempted = true;
                var result = await SongPreview.Replace(workspace, path, snapshot, confirmed.Sections,
                    draft.Edits, draft.Labels, _cancellation.Token);
                _snapshot = snapshot with { Saved = result.Saved };
                _confirmed = new SongFormState(result.Sections, draft.Edits, draft.Labels);
                _state = _confirmed;
                _data = _data with { Snapshot = _snapshot };
                sectionsSaved = true;
                if (!draft.Sections.SequenceEqual(_confirmed.Sections))
                {
                    _selected.Clear();
                    _anchor = -1;
                    if (_openMenu is { } menu)
                    {
                        foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = false;
                        _redrawAfterMenu = true;
                    }
                    else if (!_closed) Draw();
                }
            }
            if (formChanged && _snapshot is { } savedSnapshot)
                await FollowSections(workspace, savedSnapshot);
            if (!SpecialMomentEditor.Same(_moments, _confirmedMoments))
            {
                if (_snapshot is not { } momentSnapshot || _data.MomentError is not null)
                    throw new InvalidOperationException(L("Reopen the song before saving special moments."));
                var result = await SongPreview.ReplaceMoments(workspace, path, momentSnapshot,
                    _data.MomentRevision, _moments, _cancellation.Token);
                _moments = _confirmedMoments = result.Moments;
                _data = _data with { Moments = result.Moments, MomentRevision = result.MomentRevision, MomentError = null };
                momentsSaved = true;
                UpdateMomentControls();
            }
            if (_genre.Dirty && _genre.Snapshot is { } genre)
            {
                songAttempted = true;
                var updated = await SongGenre.Change(workspace, path, _genre.Selected, genre, _cancellation.Token);
                _genre.SetSnapshot(updated);
                await RefreshAfterGenre(workspace);
            }
            if (_lightingDraft is { Dirty: true } lighting)
            {
                if (_snapshot is not { } lightingSnapshot || _lightingSelection is not { } selection
                    || selection != EditingSelection)
                    throw new InvalidOperationException(L("The set or rig changed. Return to the original selection to save your lighting changes."));
                if (!model.BeginLightingPreparation(selection))
                    throw new InvalidOperationException(L("Stop the show and song preparation before generating lighting."));
                lightingReserved = true;
                _generating = true;
                lightingAttempted = true;
                var revision = await SongLighting.SaveEditor(workspace, path, lightingSnapshot, selection,
                    lighting.Data, lighting.Operations());
                lighting.Accept(revision);
                _editStatus.Text = L("Section lighting saved.");
            }
            if (_saveFailed)
            {
                _saveFailed = false;
                _editStatus.Text = L("Shift-click to select a range; right-click to edit. Drag boundaries to move them. Press S to split at the playhead and Ctrl+S to save.");
            }
            if (formChanged)
                _editStatus.Text = _followProblem is null
                    ? L("Sections saved. Saved shows now follow them.") + (_followedLighting ? " " +
                        L("Review remapped lighting: timing takes priority over section names, merges keep the first section's choices, and earlier lighting is available in history.") : "")
                    : L("Sections saved, but the saved shows could not be updated: {0}", _followProblem);
            if (momentsSaved) _momentStatus.Text = L("{0} special moments saved; they apply on the next song load.", _moments.Length);
            return true;
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException or OperationCanceledException)
        {
            var message = lightingAttempted
                ? L("Lighting changes could not be confirmed. Your edits are still open; check the saved lighting before trying again: {0}", e.Message)
                : momentsSaved
                ? L("Special moments were saved, but another song change could not be saved: {0}", e.Message)
                : sectionsSaved && _genre.Dirty
                ? L("Sections were saved, but the genre could not be saved: {0}", e.Message)
                : L("Could not save song changes: {0}", e.Message);
            _saveFailed = true;
            if (_closed) CrashLog.Write("Amadeus DMX", e, "saving song sections after leaving the editor");
            else _editStatus.Text = message;
            return false;
        }
        finally
        {
            if (lightingReserved) model.EndLightingPreparation();
            _generating = false;
            model.EndSongActivity(activity);
            _processing = false;
            if (!_closed)
            {
                _genre.Control.IsEnabled = !_genreLoading && _lightingDraft?.Dirty != true;
                UpdateScope();
                if (songAttempted || _lightingDraft?.Dirty != true && _lightingSelection is { } selection
                    && (selection != EditingSelection || workspace != model.Workspace))
                    InvalidateLighting();
                else RefreshLightingPanel();
                if (_lightingReloadRequested) _ = LoadLighting();
            }
            if (_closed) { _cancellation.Cancel(); _cancellation.Dispose(); }
            else if (!model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    /// Moves the saved show (and writes the timecode show) onto the sections just saved. Never fails the save:
    /// performance moves the regular show onto the new sections anyway.
    async Task FollowSections(Workspace workspace, SongEditSnapshot snapshot)
    {
        _followProblem = null;
        _followedLighting = false;
        if (EditingSelection.Rig.Length == 0 || EditingSelection.Set.Length == 0 || !model.BeginLightingPreparation()) return;
        try
        {
            _editStatus.Text = L("Updating the saved shows…");
            _followedLighting = await SongLighting.Follow(workspace, path, snapshot,
                EditingSelection, model.EngineEnvironment);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            _followProblem = e.Message;
        }
        finally
        {
            model.EndLightingPreparation();
        }
    }

    async Task RefreshAfterGenre(Workspace workspace)
    {
        try
        {
            var result = await SongPreview.Read(workspace, path, _cancellation.Token);
            if (_closed) return;
            if (result.Form == "error") throw new InvalidOperationException(result.Error);
            _data = result;
            _snapshot = result.Snapshot;
            _state = _confirmed = new SongFormState(result.Sections, result.Snapshot?.Saved?.Edits.Sections ?? [],
                result.Snapshot?.Saved?.Edits.Labels ?? []);
            _moments = _confirmedMoments = result.Moments?.ToArray() ?? [];
            _momentStatus.Text = result.MomentError is { } momentError
                ? L("Saved special moments could not be read: {0}", momentError)
                : L("{0} special moments. They apply on the next song load and sharing follows the song's section scope.",
                    _moments.Length);
            UpdateScope();
            UpdateMomentControls();
            _selected.Clear(); _anchor = -1; _undo.Clear(); _redo.Clear();
            _status.Text = L("Genre saved. The new genre applies when the show is restarted. Existing saved lighting may need review.");
            if (_openMenu is { } menu)
            {
                foreach (var item in menu.Items.OfType<MenuFlyoutItem>()) item.IsEnabled = false;
                _redrawAfterMenu = true;
            }
            else Draw();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            _snapshot = null; _state = null; _confirmed = null;
            UpdateScope();
            _status.Text = L("Genre saved, but the song could not be refreshed. Reopen it: {0}", e.Message);
        }
    }

    async Task AutoAnalyse()
    {
        if (_processing || _analysing || _leaving || _state is not { } state || _confirmed is not { } confirmed
            || _snapshot is not { } snapshot || _data is not { } data || _workspace is not { } workspace
            || _timeline.XamlRoot is not { } root || _selected.Count == 0) return;
        if (LightingDraftBlocksForm()) return;
        var selected = _selected.Order().ToArray();
        _analysing = true;
        UpdateScope();
        var activity = model.BeginSongActivity(L("Analysing selected sections…"));
        if (_back is not null) _back.IsEnabled = false;
        _editStatus.Text = L("Analysing selected sections…");
        using var cancellation = CancellationTokenSource.CreateLinkedTokenSource(_cancellation.Token);
        try
        {
            var progress = new SongPreparationDialog(root, L("Analysing selected sections…"), [path], cancellation.Cancel);
            var names = await progress.Run(async view =>
            {
                view.Start(path, L("Analysing selected sections…"));
                var result = await SongPreview.Reanalyse(workspace, path, snapshot,
                    selected.Select(i => state.Sections[i]).ToArray(), confirmed.Sections, state.Edits, state.Labels,
                    cancellation.Token);
                view.Set(path, SongAnalysisState.Complete, "");
                return result;
            });
            if (_closed) return;
            Submit(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, selected, names));
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            if (!_closed) _editStatus.Text = L("Section analysis cancelled; your changes are still open.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_closed) _editStatus.Text = L("Could not analyse these sections: {0}", e.Message);
        }
        finally
        {
            model.EndSongActivity(activity);
            _analysing = false;
            if (!_closed) UpdateScope();
            if (!_closed && !_processing && _back is not null) _back.IsEnabled = true;
            if (!_closed && !model.Updates.IsBusy()) model.Updates.BecameIdle();
        }
    }

    void DrawBeatgrid(SongPreviewData data, double width, double top, double height)
    {
        _gridlines.Children.Clear();
        var spacing = data.Beats.Length > 1
            ? (data.Beats[^1] - data.Beats[0]) / (data.Beats.Length - 1) / data.Duration * width : 0;
        var bars = data.Bars.Select((beat, bar) => (beat, bar)).ToDictionary(pair => pair.beat, pair => pair.bar);
        var left = _gridLeft = _scroll.HorizontalOffset - _scroll.ViewportWidth - 2;
        var right = _gridRight = _scroll.HorizontalOffset + _scroll.ViewportWidth * 2 + 2;
        for (var i = 0; i < data.Beats.Length; i++)
        {
            var x = data.Beats[i] / data.Duration * width;
            if (x < left || x > right) continue;
            var isBar = bars.ContainsKey(i);
            if (!isBar && spacing < 8 || isBar && spacing * 4 < 4) continue;
            var line = new Line
            {
                X1 = x, X2 = x, Y1 = top, Y2 = top + height, IsHitTestVisible = false,
                Stroke = Tint.Brush(Tint.White, isBar ? 0.45 : 0.2),
                StrokeThickness = isBar ? 1.2 : 0.5,
            };
            _gridlines.Children.Add(line);
        }
        foreach (var section in (_state?.Sections ?? data.Sections).Skip(1))
        {
            var x = section.Start / data.Duration * width;
            if (x < left || x > right) continue;
            _gridlines.Children.Add(new Line
            {
                X1 = x, X2 = x, Y1 = top, Y2 = top + height, IsHitTestVisible = false,
                Stroke = SectionBrush(section.Name), StrokeThickness = 2.5,
            });
        }
    }

    void RefreshBeatgrid()
    {
        if (_closed || _drawing || _data is not { } data || !double.IsFinite(_timeline.Width) || _timeline.Width <= 0) return;
        if (_scroll.HorizontalOffset >= _gridLeft && _scroll.HorizontalOffset + _scroll.ViewportWidth <= _gridRight) return;
        DrawBeatgrid(data, _timeline.Width, 70, 112);
    }

    static Windows.UI.Color MomentTint(string kind) => kind switch
    {
        "hit" => Tint.Orange,
        "prechorus_drop" => Tint.Blue,
        "final_hit_fade" => Tint.Red,
        "hard_transition" => Tint.Purple,
        _ => Tint.Gray,
    };

    void BeginMomentDrag(string id, string handle, BoundaryHandle marker, PointerRoutedEventArgs e)
    {
        if (!CanEditMoments() || _data is not { } data || !e.GetCurrentPoint(marker).Properties.IsLeftButtonPressed)
            return;
        SetFollow(false);
        if (!marker.CapturePointer(e.Pointer)) return;
        SelectMoment(id, EditorKeys.ShiftDown, EditorKeys.ControlDown);
        marker.Focus(FocusState.Pointer);
        _dragMomentId = id;
        _dragMomentHandle = handle;
        var moment = _moments.First(moment => moment.Id == id);
        _momentDragStart = _momentDragPosition = handle == "end" ? moment.Time + moment.Duration
            : handle == "release" ? moment.Release ?? moment.Time + moment.Duration
            : handle == "lead" ? moment.LeadStart ?? moment.Time : moment.Time;
        _momentDragMarker = new Rectangle { Width = 3, Height = 42, Fill = Tint.Brush(Tint.White), IsHitTestVisible = false };
        Canvas.SetTop(_momentDragMarker, 192);
        Canvas.SetLeft(_momentDragMarker, _momentDragPosition / data.Duration * _timeline.Width);
        _timeline.Children.Add(_momentDragMarker);
        e.Handled = true;
    }

    void DragMoment(BoundaryHandle marker, PointerRoutedEventArgs e)
    {
        if (_dragMomentId is null || _data is not { } data || _momentDragMarker is null
            || !double.IsFinite(_timeline.Width) || _timeline.Width <= 0) return;
        _momentDragPosition = Math.Clamp(e.GetCurrentPoint(_timeline).Position.X / _timeline.Width * data.Duration,
            0, data.Duration);
        Canvas.SetLeft(_momentDragMarker, _momentDragPosition / data.Duration * _timeline.Width);
        e.Handled = true;
    }

    void EndMomentDrag(BoundaryHandle marker, PointerRoutedEventArgs e)
    {
        if (_dragMomentId is not { } id || _data is not { } data || _state is not { } state) return;
        var time = _momentDragPosition;
        _dragMomentId = null;
        _momentDragMarker = null;
        marker.ReleasePointerCapture(e.Pointer);
        try
        {
            if (Math.Abs(time - _momentDragStart) * _timeline.Width / data.Duration < 3)
                Draw();
            else
            {
                var next = SpecialMomentEditor.Move(_moments, id, time, data.Beats, state.Sections, data.Duration,
                    _dragMomentHandle);
                if (SpecialMomentEditor.Same(_moments, next)) Draw();
                else SetMoments(next, record: true);
            }
        }
        catch (InvalidOperationException ex)
        {
            _momentStatus.Text = L("Could not move the special moment: {0}", L(ex.Message));
            Draw();
        }
        e.Handled = true;
    }

    void BeginDrag(int index, BoundaryHandle handle, PointerRoutedEventArgs e)
    {
        if (_analysing || _processing || _leaving || _snapshot is null || _state is null || _data is null
            || !e.GetCurrentPoint(handle).Properties.IsLeftButtonPressed) return;
        if (LightingDraftBlocksForm()) return;
        SetFollow(false);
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
        double snapped;
        if (Math.Abs(time - start) <= tolerance && Math.Abs(time - start) <= Math.Abs(time - end)) snapped = start;
        else if (Math.Abs(time - end) <= tolerance) snapped = end;
        else if (end - start < 0.2)
        {
            _editStatus.Text = L("A section must be at least 0.1 seconds long.");
            return;
        }
        else snapped = SongFormEditor.SnapOrFree(data.Beats, time, start + 0.1, end - 0.1);
        _dragPosition = snapped;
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

    void SetFollow(bool enabled)
    {
        _follow.SetEnabled(enabled);
        if (_followButton is not null) _followButton.IsChecked = enabled;
        if (enabled) MovePlayhead(requested: true);
    }

    void PlaybackEnded(MediaPlayer player)
    {
        if (_closed || !ReferenceEquals(_player, player)) return;
        _follow.PlaybackEnded();
        try
        {
            if (player.PlaybackSession.CanPause) player.Pause();
            player.PlaybackSession.Position = TimeSpan.Zero;
            _playbackError.Text = "";
            Canvas.SetLeft(_playhead, 0);
        }
        catch (COMException ex) { _playbackError.Text = L("Could not seek in this song: {0}", ex.Message); }
    }

    void MovePlayhead(bool requested = false)
    {
        if (_data is not { } data || _player is not { } player || _closed) return;
        var session = player.PlaybackSession;
        var position = Math.Clamp(session.Position.TotalSeconds / data.Duration, 0, 1);
        Canvas.SetLeft(_playhead, position * _timeline.Width);
        var playing = session.PlaybackState == MediaPlaybackState.Playing;
        if (_seeking || _dragIndex >= 0 || !double.IsFinite(_timeline.Width) || _scroll.ViewportWidth <= 0) return;
        var target = _follow.Offset(position, _timeline.Width, _scroll.ViewportWidth, playing, requested);
        if (target is { } offset && Math.Abs(offset - _scroll.HorizontalOffset) > 0.25)
            _scroll.ChangeView(offset, null, null, true);
    }

    void Seek(double fraction)
    {
        if (_data is not { } data || _player is not { } player || !player.PlaybackSession.CanSeek)
        {
            _playbackError.Text = L("This song is not ready to seek.");
            return;
        }
        try { player.PlaybackSession.Position = TimeSpan.FromSeconds(Math.Clamp(fraction, 0, 1) * data.Duration); }
        catch (COMException ex) { _playbackError.Text = L("Could not seek in this song: {0}", ex.Message); return; }
        _follow.Seeked();
        _playbackError.Text = "";
        MovePlayhead(requested: true);
    }

    void TogglePlayback()
    {
        if (_player is not { } player || _data is null)
        {
            _playbackError.Text = L("This song is not ready to play.");
            return;
        }

        try
        {
            if (player.PlaybackSession.PlaybackState == MediaPlaybackState.Playing) player.Pause();
            else player.Play();
            _playbackError.Text = "";
        }
        catch (COMException ex) { _playbackError.Text = L("Could not play this song: {0}", ex.Message); }
    }

    bool PlaybackShortcutAvailable()
    {
        if (_closed || _leaving || _openMenu is not null || _timeline.XamlRoot is not { } root) return false;
        for (var focused = FocusManager.GetFocusedElement(root) as DependencyObject;
             focused is not null; focused = VisualTreeHelper.GetParent(focused))
            if (focused is TextBox or RichEditBox or PasswordBox or NumberBox or AutoSuggestBox or ContentDialog
                or MenuFlyoutPresenter or FlyoutPresenter or ComboBoxItem or ComboBox { IsDropDownOpen: true }) return false;
        return true;
    }

    bool MomentShortcutAvailable()
    {
        if (!CanEditMoments() || !PlaybackShortcutAvailable() || _timeline.XamlRoot is not { } root) return false;
        for (var focused = FocusManager.GetFocusedElement(root) as DependencyObject;
             focused is not null; focused = VisualTreeHelper.GetParent(focused))
            if (ReferenceEquals(focused, _scroll) || ReferenceEquals(focused, _copyMomentsButton)
                || ReferenceEquals(focused, _deleteMomentsButton)) return true;
        return false;
    }

    void PlaybackWithoutFocus(KeyboardAcceleratorInvokedEventArgs e, bool start)
    {
        if (!PlaybackShortcutAvailable() || _timeline.XamlRoot is not { } root
            || FocusManager.GetFocusedElement(root) is not null || VisualTreeHelper.GetOpenPopupsForXamlRoot(root).Count > 0) return;
        e.Handled = true;
        if (start) Seek(0);
        else TogglePlayback();
    }

    static Brush SectionBrush(string name) => name switch
    {
        "" => ShowUI.Ink(0.16),
        _ => Tint.Brush(Tint.From(Sections.SongColor(name)), 0.85),
    };

    static string SectionName(string name) => name switch
    {
        "intro" => L("Intro"), "verse" => L("Verse"), "verse2" => L("Verse 2"), "prechorus" => L("Prechorus"),
        "chorus" => L("Chorus"), "bridge" => L("Bridge"), "middle" => L("Middle"),
        "instrumental" => L("Instrumental"), "instrumental2" => L("Instrumental 2"),
        "drop" => L("Drop"), "outro" => L("Outro"), "groove" => L("Groove"),
        "buildup" => L("Buildup"), "breakdown" => L("Breakdown"), _ => L("Phrase"),
    };
}
