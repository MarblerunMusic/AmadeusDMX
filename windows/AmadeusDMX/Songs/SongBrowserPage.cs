using System.ComponentModel;
using System.Text.Json;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;

namespace AmadeusDMX;

public sealed class SongBrowserPage
{
    sealed class Folder(SongFolder value)
    {
        public SongFolder Value { get; } = value;
        public int Version { get; set; }
        public bool Loaded { get; set; }
        public override string ToString() => Value.Name;
    }

    readonly AppModel _model;
    readonly TreeView _tree = new() { SelectionMode = TreeViewSelectionMode.Single };
    readonly ListView _songs = new() { SelectionMode = ListViewSelectionMode.Extended };
    readonly TreeView _favoriteTree = new() { SelectionMode = TreeViewSelectionMode.Single, MaxHeight = 160 };
    readonly SongFolderFavorites _favoriteStore;
    readonly TextBlock _favoriteStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    Button? _favoriteButton;
    List<string> _favorites = [];
    bool _favoritesReady, _changingSelection;
    readonly TextBlock _treeStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _path = UI.Text("", Font.Headline).Lines(1);
    readonly TextBlock _status = UI.Text(L("Select a folder to see its songs."), Font.Callout).Secondary().Wrap();
    readonly TextBlock _queueStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly Dictionary<string, SongRow> _rows = new(StringComparer.OrdinalIgnoreCase);
    DropDownButton? _prepareButton;
    Button? _cancelButton;
    int _rootsVersion, _selectionVersion;
    bool _started, _isLoaded, _queueWasRunning;
    CancellationTokenSource? _statusCancellation;

    public SongBrowserPage(AppModel model)
    {
        _model = model;
        _favoriteStore = new SongFolderFavorites(Workspace.DefaultDataFolder);
    }

    public FrameworkElement Build()
    {
        _tree.Expanding += (sender, e) =>
        {
            if (e.Node.Content is Folder { Loaded: false }) _ = LoadFolders(e.Node);
        };
        _tree.SelectionChanged += (_, _) =>
        {
            if (_changingSelection) return;
            if (_tree.SelectedNode?.Content is Folder folder) _ = LoadSongs(folder.Value.Path);
            else
            {
                _statusCancellation?.Cancel();
                ++_selectionVersion;
                _path.Text = "";
                _rows.Clear();
                _songs.ItemsSource = null;
                _status.Text = L("Select a folder to see its songs.");
            }
            if (_tree.SelectedNode is not null)
            {
                _changingSelection = true;
                _favoriteTree.SelectedNode = null;
                _changingSelection = false;
            }
            UpdateFavoriteButton();
        };
        _tree.ContextRequested += FolderMenu;
        _favoriteTree.ContextRequested += FolderMenu;
        _songs.ContextRequested += SongsMenu;
        _songs.SelectionChanged += (_, _) => UpdateQueue();
        _favoriteTree.Expanding += (sender, e) =>
        {
            if (e.Node.Content is Folder { Loaded: false }) _ = LoadFolders(e.Node);
        };
        _favoriteTree.SelectionChanged += (_, _) =>
        {
            if (_changingSelection) return;
            _changingSelection = true;
            _tree.SelectedNode = null;
            _changingSelection = false;
            if (_favoriteTree.SelectedNode?.Content is Folder folder) _ = LoadSongs(folder.Value.Path);
            else
            {
                _statusCancellation?.Cancel();
                ++_selectionVersion;
                _path.Text = "";
                _rows.Clear();
                _songs.ItemsSource = null;
                _status.Text = L("Select a folder to see its songs.");
            }
            UpdateFavoriteButton();
        };
        var refresh = UI.IconButton("arrow.triangle.2.circlepath", L("Refresh folders and songs"), () => _ = Refresh());
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(refresh, L("Refresh folders and songs"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_tree, L("Folders"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_songs, L("Songs"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_favoriteTree, L("Favourite folders"));
        var left = new Grid { Padding = new Thickness(12, 12, 8, 12) };
        left.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        left.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        left.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        left.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        _favoriteButton = UI.IconButton("star", L("Add to favourites"), ToggleFavorite);
        UpdateFavoriteButton();
        var header = UI.HStack(8, UI.Text(L("Folders"), Font.Headline).Grow(), _favoriteButton, refresh);
        var favorites = UI.VStack(4, UI.Text(L("Favourite folders"), Font.Subheadline).Secondary().Bold(),
            _favoriteStatus, _favoriteTree).Margin(0, 4, 0, 8);
        Grid.SetRow(favorites, 1);
        Grid.SetRow(_treeStatus, 2);
        Grid.SetRow(_tree, 3);
        left.Children.Add(header);
        left.Children.Add(favorites);
        left.Children.Add(_treeStatus);
        left.Children.Add(_tree);

        var right = new Grid { Padding = new Thickness(16, 12, 16, 12) };
        right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        right.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        right.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        _prepareButton = UI.MenuButton(UI.Text(L("Song preparation")), () => PreparationMenu(includeDownload: true));
        _prepareButton.Tooltip(L("Analyse audio and separate instruments offline, without generating a light show."));
        _cancelButton = UI.Button(L("Stop preparation"), StopAnalysis);
        var actions = UI.HStack(8, _prepareButton, _cancelButton);
        Grid.SetRow(actions, 2);
        Grid.SetRow(_queueStatus, 3);
        Grid.SetRow(_status, 1);
        Grid.SetRow(_songs, 4);
        right.Children.Add(_path);
        right.Children.Add(_status);
        right.Children.Add(actions);
        right.Children.Add(_queueStatus);
        right.Children.Add(_songs);
        UpdateQueue();

        var root = new Grid();
        root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(280), MinWidth = 180 });
        root.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
        root.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
        var divider = UI.Divider(vertical: true);
        Grid.SetColumn(divider, 1);
        Grid.SetColumn(right, 2);
        root.Children.Add(left);
        root.Children.Add(divider);
        root.Children.Add(right);
        root.Loaded += (_, _) =>
        {
            _isLoaded = true;
            _model.SongAnalysis.Changed += QueueChanged;
            _model.PropertyChanged += ModelChanged;
            _model.Feed.PropertyChanged += FeedChanged;
            _queueWasRunning = _model.SongAnalysis.IsRunning;
            QueueChanged();
            if (!_started) { _started = true; LoadFavorites(); _ = LoadRoots(); }
            else if (_rows.Count > 0) _ = RefreshStatuses();
        };
        root.Unloaded += (_, _) =>
        {
            _isLoaded = false;
            _model.SongAnalysis.Changed -= QueueChanged;
            _model.PropertyChanged -= ModelChanged;
            _model.Feed.PropertyChanged -= FeedChanged;
            _statusCancellation?.Cancel();
        };
        return root;
    }

    void ModelChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(AppModel.Workspace))
        {
            QueueChanged();
            if (_isLoaded) _ = RefreshStatuses();
        }
        else if (e.PropertyName is nameof(AppModel.EngineRunning) or nameof(AppModel.ShowState))
            UpdateQueue();
    }

    void FeedChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(LiveFeed.State)) UpdateQueue();
    }

    void LoadFavorites()
    {
        try
        {
            _favorites = _favoriteStore.Load();
            _favoritesReady = true;
            ShowFavorites();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException or JsonException)
        {
            _favoriteStatus.Text = L("Could not load favourite folders: {0}", e.Message);
        }
    }

    void ShowFavorites()
    {
        var selected = (_favoriteTree.SelectedNode?.Content as Folder)?.Value.Path;
        _changingSelection = true;
        _favoriteTree.RootNodes.Clear();
        foreach (var path in _favorites)
        {
            var node = Node(new SongFolder(path, path));
            _favoriteTree.RootNodes.Add(node);
            if (path == selected) _favoriteTree.SelectedNode = node;
        }
        _changingSelection = false;
        _favoriteStatus.Text = _favorites.Count == 0 ? L("Right-click a folder to add it here.") : "";
        UpdateFavoriteButton();
        if (selected is not null && _favoriteTree.SelectedNode is null)
        {
            _statusCancellation?.Cancel();
            ++_selectionVersion;
            _path.Text = "";
            _rows.Clear();
            _songs.ItemsSource = null;
            _status.Text = L("Select a folder to see its songs.");
        }
    }

    void ChangeFavorite(string path, bool add)
    {
        if (!_favoritesReady) return;
        try
        {
            _favorites = add ? _favoriteStore.Add(_favorites, path) : _favoriteStore.Remove(_favorites, path);
            ShowFavorites();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            _favoriteStatus.Text = L("Could not save favourite folders: {0}", e.Message);
        }
    }

    void FolderMenu(UIElement sender, ContextRequestedEventArgs e)
    {
        DependencyObject? target = e.OriginalSource as DependencyObject;
        while (target is not null && target is not TreeViewItem) target = VisualTreeHelper.GetParent(target);
        if (sender is not TreeView tree || target is not TreeViewItem item
            || tree.NodeFromContainer(item)?.Content is not Folder folder) return;
        var favorite = _favoritesReady && _favoriteStore.Contains(_favorites, folder.Value.Path);
        var action = UI.Item(favorite ? L("Remove from favourites") : L("Add to favourites"),
            () => ChangeFavorite(folder.Value.Path, !favorite));
        action.IsEnabled = _favoritesReady;
        var prepare = UI.Item(L("Prepare songs in this folder (no subfolders)"), () => _ = StartFolder(folder.Value.Path));
        prepare.IsEnabled = CanPrepare;
        var menu = UI.Menu(action, prepare);
        if (e.TryGetPosition(item, out var point)) menu.ShowAt(item, point);
        else menu.ShowAt(item);
        e.Handled = true;
    }

    void SongsMenu(UIElement sender, ContextRequestedEventArgs e)
    {
        DependencyObject? target = e.OriginalSource as DependencyObject;
        while (target is not null && target is not ListViewItem) target = VisualTreeHelper.GetParent(target);
        if (target is not ListViewItem item) return;
        if (!item.IsSelected)
        {
            _songs.SelectedItems.Clear();
            _songs.SelectedItems.Add(item);
        }
        var menu = PreparationMenu(includeDownload: false);
        if (e.TryGetPosition(item, out var point)) menu.ShowAt(item, point);
        else menu.ShowAt(item);
        e.Handled = true;
    }

    static readonly SongPreparationKind[] Both = [SongPreparationKind.Audio, SongPreparationKind.Instruments];

    bool CanPrepare => _model.Workspace is not null && !_model.EngineRunning
        && _model.Feed.State != FeedState.Connected && !_model.SongAnalysis.IsRunning;
    bool CanPrepareSelected => CanPrepare && _songs.SelectedItems.Count > 0;

    MenuFlyout PreparationMenu(bool includeDownload)
    {
        var all = UI.Item(L("Analyse audio and separate instruments"), () => StartSelected(Both));
        var audio = UI.Item(L("Analyse selected audio"), () => StartSelected([SongPreparationKind.Audio]));
        var instruments = UI.Item(L("Separate selected instruments"), () => StartSelected([SongPreparationKind.Instruments]));
        all.IsEnabled = audio.IsEnabled = instruments.IsEnabled = CanPrepareSelected;
        return UI.Menu(all, audio, instruments, includeDownload ? UI.Separator() : null,
            includeDownload ? UI.Item(L("Download instrument model…"), () => _ = DownloadModel()) : null);
    }

    void StartSelected(SongPreparationKind[] kinds)
    {
        if (!CanPrepareSelected || _model.Workspace is not { } workspace) return;
        var selected = _songs.SelectedItems.OfType<ListViewItem>().Select(row => row.Tag).OfType<string>().ToList();
        if (selected.Count > 0) _model.SongAnalysis.Start(workspace, selected, kinds);
    }

    async Task StartFolder(string path)
    {
        if (!CanPrepare || _model.Workspace is not { } workspace) return;
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (!CanPrepare || workspace != _model.Workspace)
            {
                _treeStatus.Text = L("Song preparation could not start because the show or workspace changed.");
                return;
            }
            if (files.Count == 0) _treeStatus.Text = L("No supported audio files in this folder.");
            else { _treeStatus.Text = ""; _model.SongAnalysis.Start(workspace, files, Both); }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            _treeStatus.Text = L("Could not read this folder: {0}", e.Message);
        }
    }

    async Task DownloadModel()
    {
        if (!CanPrepare || _model.Workspace is not { } workspace || _prepareButton?.XamlRoot is not { } root) return;
        if (!await Dialogs.Confirm(root, L("Download instrument model?"),
                L("This downloads the Demucs separation model from the internet for offline use. Install Instrument analysis in Settings first. No songs are uploaded."),
                L("Download"))) return;
        if (!CanPrepare || workspace != _model.Workspace)
        {
            _queueStatus.Text = L("Song preparation could not start because the show or workspace changed.");
            return;
        }
        _model.SongAnalysis.DownloadModel(workspace);
    }

    void StopAnalysis() => _model.SongAnalysis.StopAndWait();

    void QueueChanged()
    {
        var queue = _model.SongAnalysis;
        var entries = queue.Workspace == _model.Workspace
            ? queue.Items.GroupBy(item => item.Path, StringComparer.OrdinalIgnoreCase)
                .ToDictionary(group => group.Key, group => group.ToDictionary(item => item.Kind), StringComparer.OrdinalIgnoreCase)
            : new Dictionary<string, Dictionary<SongPreparationKind, SongAnalysisItem>>(StringComparer.OrdinalIgnoreCase);
        foreach (var (path, row) in _rows)
            row.SetJobs(entries.GetValueOrDefault(path), queue.IsRunning);
        if (_queueWasRunning && !queue.IsRunning && _isLoaded) _ = RefreshStatuses();
        _queueWasRunning = queue.IsRunning;
        UpdateQueue();
    }

    void UpdateQueue()
    {
        if (_prepareButton is null || _cancelButton is null) return;
        var queue = _model.SongAnalysis;
        _prepareButton.IsEnabled = CanPrepare;
        _cancelButton.IsEnabled = queue.IsRunning;
        var current = queue.Items.FirstOrDefault(item => item.State == SongAnalysisState.Running);
        var done = queue.Items.Count(item => item.State == SongAnalysisState.Complete);
        var failures = queue.Items.Where(item => item.State == SongAnalysisState.Failed).ToList();
        var downloadingModel = queue.Items.Count == 1 && queue.Items[0].Kind == SongPreparationKind.ModelDownload;
        if (queue.StopError is { Length: > 0 } error)
            _queueStatus.Text = L("Could not stop song preparation: {0}. Try again; a new show cannot start until it stops.", error);
        else if (queue.IsRunning && queue.StopRequested)
            _queueStatus.Text = L("Stopping song preparation…");
        else if (queue.IsRunning && current?.Kind == SongPreparationKind.ModelDownload)
            _queueStatus.Text = L("Downloading the instrument model…");
        else if (queue.IsRunning && current is not null)
            _queueStatus.Text = L("Preparing step {0} of {1}: {2} — {3}", done + failures.Count + 1, queue.Items.Count,
                System.IO.Path.GetFileName(current.Path), current.Kind == SongPreparationKind.Audio ? L("Audio analysis") : L("Instruments"));
        else if (queue.IsRunning)
            _queueStatus.Text = L("Starting song preparation…");
        else if (_model.EngineRunning || _model.Feed.State == FeedState.Connected)
            _queueStatus.Text = L("Stop the show before preparing songs.");
        else if (downloadingModel && queue.WasStopped)
            _queueStatus.Text = L("Instrument model download stopped.");
        else if (downloadingModel && failures.Count > 0)
            _queueStatus.Text = L("Instrument model download failed.");
        else if (downloadingModel)
            _queueStatus.Text = L("Instrument model downloaded for offline use.");
        else if (queue.WasStopped)
            _queueStatus.Text = L("Song preparation stopped: {0} steps completed, {1} failed.", done, failures.Count);
        else if (queue.Items.Count > 0)
            _queueStatus.Text = L("Song preparation finished: {0} steps completed, {1} failed.", done, failures.Count);
        else
            _queueStatus.Text = L("Prepare songs offline without generating a light show. Instrument caches use about 11 MB per minute, plus working space and decoded copies.");
        if (!queue.IsRunning && failures.LastOrDefault() is { } failed)
            _queueStatus.Text += downloadingModel
                ? " " + DisplayError(failed.Error)
                : " " + L("Last error in {0}: {1}", System.IO.Path.GetFileName(failed.Path), DisplayError(failed.Error));
    }

    static string DisplayError(string? error) => error switch
    {
        "The instrument separation model is not available locally. Use Download instrument model while online." =>
            L("The instrument separation model is not available locally. Use Download instrument model while online."),
        "Instrument analysis is not installed. Install it in Settings before preparing instruments." =>
            L("Instrument analysis is not installed. Install it in Settings before preparing instruments."),
        "Install Instrument analysis in Settings before downloading its separation model." =>
            L("Install Instrument analysis in Settings before downloading its separation model."),
        _ => error ?? "",
    };

    string? SelectedFolder => (_favoriteTree.SelectedNode?.Content as Folder)?.Value.Path
        ?? (_tree.SelectedNode?.Content as Folder)?.Value.Path;

    void ToggleFavorite()
    {
        if (SelectedFolder is { } path) ChangeFavorite(path, !_favoriteStore.Contains(_favorites, path));
    }

    void UpdateFavoriteButton()
    {
        if (_favoriteButton is null) return;
        var path = SelectedFolder;
        var favorite = path is not null && _favoriteStore.Contains(_favorites, path);
        var label = favorite ? L("Remove from favourites") : L("Add to favourites");
        _favoriteButton.IsEnabled = _favoritesReady && path is not null;
        _favoriteButton.Content = UI.Icon(favorite ? "star.fill" : "star", 14);
        _favoriteButton.Tooltip(label);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_favoriteButton, label);
    }

    static TreeViewNode Node(SongFolder folder)
    {
        var node = new TreeViewNode { Content = new Folder(folder) };
        node.Children.Add(new TreeViewNode { Content = L("Loading folders…") });
        return node;
    }

    async Task LoadRoots()
    {
        _statusCancellation?.Cancel();
        var version = ++_rootsVersion;
        ++_selectionVersion;
        _treeStatus.Text = L("Loading folders…");
        _path.Text = "";
        _status.Text = L("Select a folder to see its songs.");
        _rows.Clear();
        _songs.ItemsSource = null;
        try
        {
            var drives = await Task.Run(SongBrowser.Drives);
            if (version != _rootsVersion) return;
            _tree.RootNodes.Clear();
            var music = Environment.GetFolderPath(Environment.SpecialFolder.MyMusic);
            if (music.Length > 0) _tree.RootNodes.Add(Node(new SongFolder(L("Music"), music)));
            foreach (var drive in drives) _tree.RootNodes.Add(Node(drive));
            _treeStatus.Text = "";
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version == _rootsVersion) _treeStatus.Text = L("Could not load folders: {0}", e.Message);
        }
    }

    async Task LoadFolders(TreeViewNode node)
    {
        if (node.Content is not Folder folder) return;
        var version = ++folder.Version;
        var roots = _rootsVersion;
        _treeStatus.Text = L("Loading folders…");
        if (!folder.Loaded) node.Children[0].Content = L("Loading folders…");
        try
        {
            var folders = await Task.Run(() => SongBrowser.Folders(folder.Value.Path));
            if (version != folder.Version || roots != _rootsVersion) return;
            var old = node.Children.ToList();
            foreach (var child in folders) node.Children.Add(Node(child));
            foreach (var child in old) node.Children.Remove(child);
            folder.Loaded = true;
            _treeStatus.Text = "";
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version != folder.Version || roots != _rootsVersion) return;
            if (!folder.Loaded) node.Children[0].Content = L("Could not load folders. Collapse and expand to retry.");
            _treeStatus.Text = L("Could not open {0}: {1}", folder.Value.Path, e.Message);
        }
    }

    async Task LoadSongs(string path)
    {
        _statusCancellation?.Cancel();
        var version = ++_selectionVersion;
        _path.Text = path;
        _rows.Clear();
        _songs.ItemsSource = null;
        _status.Text = L("Loading songs…");
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (version != _selectionVersion) return;
            foreach (var file in files) _rows.Add(file, new SongRow(file));
            _songs.ItemsSource = files.Select(f => _rows[f].Item).ToList();
            _status.Text = files.Count == 0 ? L("No supported audio files in this folder.")
                : files.Count == 1 ? L("1 song") : L("{0} songs", files.Count);
            QueueChanged();
            if (files.Count > 0) await RefreshStatuses();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version == _selectionVersion) _status.Text = L("Could not read this folder: {0}", e.Message);
        }

    }

    async Task RefreshStatuses()
    {
        _statusCancellation?.Cancel();
        _statusCancellation?.Dispose();
        _statusCancellation = new CancellationTokenSource();
        var cancellation = _statusCancellation.Token;
        var version = _selectionVersion;
        var files = _rows.Keys.ToList();
        if (files.Count == 0) return;
        if (_model.Workspace is not { } workspace)
        {
            _status.Text = L("Choose an engine workspace to check song cache status.");
            ShowStatuses(files.Select(f => new SongPreparationStatus(f, "error", "error", null)));
            return;
        }
        try
        {
            var statuses = await SongPreparationStatuses.Read(workspace, workspace.Environment, files, cancellation);
            if (version != _selectionVersion || cancellation.IsCancellationRequested || workspace != _model.Workspace) return;
            ShowStatuses(statuses);
            _status.Text = files.Count == 1 ? L("1 song") : L("{0} songs", files.Count);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception or InvalidOperationException or JsonException)
        {
            if (version == _selectionVersion && !cancellation.IsCancellationRequested && workspace == _model.Workspace)
            {
                _status.Text = L("Could not check song cache status: {0}", e.Message);
                ShowStatuses(files.Select(f => new SongPreparationStatus(f, "error", "error", e.Message)));
            }
        }
    }

    void ShowStatuses(IEnumerable<SongPreparationStatus> statuses)
    {
        foreach (var status in statuses)
            if (_rows.TryGetValue(status.Path, out var row)) row.SetStatus(status);
    }

    sealed class SongRow
    {
        readonly string _path;
        readonly FontIcon _analysis = UI.Icon("waveform", 12), _stems = UI.Icon(Decks.Step.InstrumentsIcon, 12);
        readonly Border _analysisIndicator, _stemsIndicator;
        SongPreparationStatus? _status;
        IReadOnlyDictionary<SongPreparationKind, SongAnalysisItem>? _jobs;
        bool _running;
        public ListViewItem Item { get; }

        public SongRow(string path)
        {
            _path = path;
            _analysisIndicator = Indicator(_analysis);
            _stemsIndicator = Indicator(_stems);
            var line = new Grid();
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(2, GridUnitType.Star) });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Grid.SetColumn(_analysisIndicator, 1);
            Grid.SetColumn(_stemsIndicator, 2);
            line.Children.Add(UI.Text(System.IO.Path.GetFileName(path), Font.Body).Lines(1));
            line.Children.Add(_analysisIndicator);
            line.Children.Add(_stemsIndicator);
            Item = new ListViewItem { Content = line, Tag = path, HorizontalContentAlignment = HorizontalAlignment.Stretch };
            Update();
        }

        static Border Indicator(FontIcon icon) => new()
        {
            Width = 26, Height = 24, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            Child = icon, HorizontalAlignment = HorizontalAlignment.Center,
        };

        public void SetStatus(SongPreparationStatus? status) { _status = status; Update(); }
        public void SetJobs(IReadOnlyDictionary<SongPreparationKind, SongAnalysisItem>? jobs, bool running) { _jobs = jobs; _running = running; Update(); }

        void Update()
        {
            static string State(string? value) => value switch
            {
                "cached" => L("Cached"),
                "missing" => L("Not cached"),
                "error" => L("Error"),
                "queued" => L("Queued"),
                "running" => L("Analysing…"),
                _ => L("Checking…"),
            };
            var analysisJob = _jobs?.GetValueOrDefault(SongPreparationKind.Audio);
            var stemsJob = _jobs?.GetValueOrDefault(SongPreparationKind.Instruments);
            string? JobState(SongAnalysisItem? job, string? cached) => job?.State switch
            {
                SongAnalysisState.Queued => "queued",
                SongAnalysisState.Running => "running",
                SongAnalysisState.Complete when _running => "cached",
                SongAnalysisState.Failed => "error",
                _ => cached,
            };
            var analysisState = JobState(analysisJob, _status?.Analysis);
            var stemsState = JobState(stemsJob, _status?.Stems);
            var analysisLabel = L("Audio analysis: {0}", State(analysisState));
            var stemsLabel = L("Instruments: {0}", State(stemsState));
            var analysisError = DisplayError(analysisJob?.State == SongAnalysisState.Failed ? analysisJob.Error : _status?.Error);
            var stemsError = DisplayError(stemsJob?.State == SongAnalysisState.Failed ? stemsJob.Error : _status?.Error);
            static void SetIndicator(Border indicator, FontIcon icon, string? state, string label, string? error)
            {
                if (state == "cached") icon.Foreground(Tint.Green);
                else if (state == "error") icon.Foreground(Tint.Red);
                else if (state is "queued" or "running") icon.Foreground(Tint.Orange);
                else icon.Secondary();
                var tooltip = state == "error" && error is { Length: > 0 }
                    ? $"{label}: {error}" : label;
                indicator.Tooltip(tooltip);
            }
            SetIndicator(_analysisIndicator, _analysis, analysisState, analysisLabel, analysisError);
            SetIndicator(_stemsIndicator, _stems, stemsState, stemsLabel, stemsError);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(Item,
                $"{System.IO.Path.GetFileName(_path)}, {analysisLabel}, {stemsLabel}");
        }
    }

    async Task Refresh()
    {
        if (_favoriteTree.SelectedNode is { Content: Folder favorite } favoriteNode)
        {
            await Task.WhenAll(LoadFolders(favoriteNode), LoadSongs(favorite.Value.Path));
            return;
        }
        if (_tree.SelectedNode is not { Content: Folder folder } node) { await LoadRoots(); return; }
        await Task.WhenAll(LoadFolders(node), LoadSongs(folder.Value.Path));
    }
}
