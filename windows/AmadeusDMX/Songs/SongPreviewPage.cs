using System.Text.Json;
using System.Runtime.InteropServices;
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;
using Windows.Media.Core;
using Windows.Media.Playback;

namespace AmadeusDMX;

public sealed class SongPreviewPage(AppModel model, string path, Action back)
{
    readonly CancellationTokenSource _cancellation = new();
    readonly TextBlock _status = UI.Text(L("Opening song…"), Font.Callout).Secondary().Wrap();
    readonly TextBlock _playbackError = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _editStatus = UI.Text(L("Select a section to change its label."), Font.Caption).Secondary().Wrap();
    readonly ComboBox _sectionType = new() { MinWidth = 140 };
    readonly List<(SongPreviewSection Section, Button Button)> _sectionButtons = [];
    Button? _saveSection, _resetSection, _back;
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
    SongPreviewSection? _selected;
    Workspace? _workspace;
    double _zoom = 1;
    bool _closed, _saving;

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
        foreach (var type in SectionTypes) _sectionType.Items.Add(new ComboBoxItem { Content = SectionName(type), Tag = type });
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_sectionType, L("Section type"));
        _sectionType.SelectionChanged += (_, _) => UpdateEditControls();
        _saveSection = UI.Button(L("Save section"), () => _ = ChangeSection(reset: false));
        _resetSection = UI.Button(L("Use automatic"), () => _ = ChangeSection(reset: true));
        var editor = UI.VStack(4, UI.HStack(8, UI.Text(L("Section type"), Font.Caption), _sectionType,
            _saveSection, _resetSection), _editStatus);
        UpdateEditControls();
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
        layout.Loaded += (_, _) => { _timer.Start(); _ = Load(); };
        layout.Unloaded += (_, _) =>
        {
            _closed = true;
            _timer.Stop();
            _cancellation.Cancel();
            _cancellation.Dispose();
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
        foreach (var section in data.Sections)
        {
            var start = Math.Clamp(section.Start, 0, data.Duration);
            var end = Math.Clamp(section.End, 0, data.Duration);
            if (end <= start) continue;
            var x = start / data.Duration * width;
            var w = (end - start) / data.Duration * width;
            var name = SectionName(section.Name);
            var label = UI.Text(name, Font.Caption).Lines(1).Margin(4, 4, 4, 0);
            label.TextTrimming = TextTrimming.CharacterEllipsis;
            var cell = new Button
            {
                Width = w, Height = sectionHeight, MinWidth = 0, MinHeight = 0, Padding = new Thickness(0),
                Background = SectionBrush(section.Name),
                BorderBrush = _selected == section ? Tint.Brush(Tint.White) : ShowUI.Ink(0.5),
                BorderThickness = _selected == section ? new Thickness(2) : new Thickness(0, 0, 1, 0),
                Content = label, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            cell.Click += (_, _) => SelectSection(section);
            cell.Tapped += (_, e) => e.Handled = true;
            _sectionButtons.Add((section, cell));
            cell.Tooltip(section.Manual ? L("{0} (manual)", name) : name);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(cell, section.Manual ? L("{0} (manual)", name) : name);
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
        Canvas.SetTop(_playhead, 20);
        _timeline.Children.Add(_playhead);
        MovePlayhead();
    }

    void SelectSection(SongPreviewSection section)
    {
        if (_saving || _data?.Snapshot is null) return;
        _selected = section;
        _sectionType.SelectedItem = _sectionType.Items.OfType<ComboBoxItem>()
            .FirstOrDefault(item => item.Tag is string name && name == section.Name);
        var scope = _data.Snapshot.Saved?.Scope == "copy"
            ? L("Changes apply to this copy.") : L("Changes are shared by identical copies.");
        _editStatus.Text = L("Selected: {0}. {1}", SectionName(section.Name), scope);
        UpdateEditControls();
        foreach (var (value, button) in _sectionButtons)
        {
            button.BorderBrush = value == section ? Tint.Brush(Tint.White) : ShowUI.Ink(0.5);
            button.BorderThickness = value == section ? new Thickness(2) : new Thickness(0, 0, 1, 0);
        }
    }

    void UpdateEditControls()
    {
        var ready = !_saving && _selected is not null && _data?.Snapshot is not null;
        _sectionType.IsEnabled = ready;
        if (_back is not null) _back.IsEnabled = !_saving;
        if (_saveSection is not null) _saveSection.IsEnabled = ready && _sectionType.SelectedItem is ComboBoxItem;
        if (_resetSection is not null) _resetSection.IsEnabled = ready && _selected?.Manual == true;
    }

    async Task ChangeSection(bool reset)
    {
        var choice = (_sectionType.SelectedItem as ComboBoxItem)?.Tag as string;
        if (_saving || _selected is not { } selected || _data is not { Snapshot: { } snapshot } data
            || (!reset && choice is null))
            return;
        if (_workspace is not { } workspace || workspace != model.Workspace)
        {
            _editStatus.Text = L("The workspace changed. Return to songs and open this track again.");
            return;
        }
        var name = reset ? null : choice;
        _saving = true;
        UpdateEditControls();
        _editStatus.Text = L("Saving section…");
        var saved = false;
        try
        {
            await SongPreview.ChangeSection(workspace, path, snapshot, selected, name, _cancellation.Token);
            saved = true;
            if (workspace != model.Workspace) throw new InvalidOperationException(L("The workspace changed."));
            var updated = await SongPreview.Read(workspace, path, _cancellation.Token);
            if (_cancellation.IsCancellationRequested) return;
            if (updated.Form != "ready" || updated.Snapshot is null)
                throw new InvalidOperationException(updated.Error ?? L("The updated song form is unavailable."));
            _data = updated;
            _selected = null;
            _sectionType.SelectedIndex = -1;
            _editStatus.Text = L("Section saved. It will apply the next time the song loads.");
            Draw();
        }
        catch (OperationCanceledException) when (_cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (!_cancellation.IsCancellationRequested)
            {
                if (saved) _data = data with { Snapshot = null };
                _editStatus.Text = saved
                    ? L("Section saved, but the preview could not refresh. Reopen the song: {0}", e.Message)
                    : L("Could not save this section: {0}", e.Message);
            }
        }
        finally
        {
            _saving = false;
            if (!_closed) UpdateEditControls();
        }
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
