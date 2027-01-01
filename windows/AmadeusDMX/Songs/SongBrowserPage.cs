using System.ComponentModel;
using System.Text.Json;
using AmadeusKit.DJ;
using Microsoft.Data.Sqlite;
using Microsoft.UI.Xaml.Input;
using Microsoft.UI.Xaml.Media;

namespace AmadeusDMX;

public sealed class SongBrowserPage
{
    const int SongsPerPage = 250;
    sealed class Folder(SongFolder value)
    {
        public SongFolder Value { get; } = value;
        public int Version { get; set; }
        public bool Loaded { get; set; }
        public override string ToString() => Value.Name;
    }

    sealed class DJList(VirtualDJList value, string label)
    {
        public VirtualDJList Value { get; } = value;
        public int Version { get; set; }
        public bool Loaded { get; set; }
        public override string ToString() => label;
    }

    sealed class DJRoot
    {
        public override string ToString() => "VirtualDJ";
    }

    sealed class DjayRoot(string? database)
    {
        public string? Database { get; } = database;
        public int Version { get; set; }
        public bool Loaded { get; set; }
        public override string ToString() => "djay Pro";
    }

    sealed class DjayNode(string database, DjayPlaylist? playlist = null)
    {
        public string Database { get; } = database;
        public DjayPlaylist? Playlist { get; } = playlist;
        public VirtualDJContents Read() => Playlist is null ? DjaySongLibrary.Read(Database) : DjaySongLibrary.Read(Playlist);
        public override string ToString() => Playlist?.Name ?? L("Local tracks");
    }

    sealed class MixxxRoot(string? database)
    {
        public string? Database { get; } = database;
        public int Version { get; set; }
        public bool Loaded { get; set; }
        public override string ToString() => "Mixxx";
    }

    sealed class MixxxGroup(string label)
    {
        public override string ToString() => label;
    }

    sealed class MixxxNode(MixxxList value, string label)
    {
        public MixxxList Value { get; } = value;
        public override string ToString() => label;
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
    readonly ProgressBar _queueProgress = new() { Minimum = 0, Maximum = 1, Height = 6, Visibility = Visibility.Collapsed };
    readonly TextBlock _genreStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly Dictionary<string, List<SongRow>> _rows = new(StringComparer.OrdinalIgnoreCase);
    Action<string>? _openSong;
    DropDownButton? _prepareButton;
    Button? _cancelButton, _retryButton, _previousPage, _nextPage;
    IReadOnlyList<VirtualDJTrack> _tracks = [];
    int _page, _pageSize = SongsPerPage;
    int _rootsVersion, _selectionVersion, _songCount, _unavailableCount, _genreVersion;
    bool _started, _isLoaded, _queueWasRunning, _genresPaused;
    CancellationTokenSource? _statusCancellation, _genreCancellation, _storageCancellation, _lightingCancellation;
    string? _preparationNotice;
    string? _lightingMessage;
    IReadOnlyList<SongLightingFailure> _lightingFailures = [];
    Workspace? _lightingFailuresWorkspace;
    int _lightingDone, _lightingTotal;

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
            else if (e.Node.Content is DJList { Loaded: false, Value.Kind: VirtualDJListKind.Directory })
                _ = LoadDJFolders(e.Node);
            else if (e.Node.Content is MixxxRoot { Loaded: false, Database: not null })
                _ = LoadMixxx(e.Node);
            else if (e.Node.Content is DjayRoot { Loaded: false, Database: not null })
                _ = LoadDjay(e.Node);
        };
        _tree.SelectionChanged += (_, _) =>
        {
            if (_changingSelection) return;
            if (_tree.SelectedNode?.Content is Folder folder) _ = LoadSongs(folder.Value.Path);
            else if (_tree.SelectedNode is { Content: DJList list } node)
            {
                if (list.Value.Kind == VirtualDJListKind.Directory)
                {
                    ClearSongs(L("Expand a VirtualDJ folder to choose a song list."));
                    node.IsExpanded = true;
                }
                else _ = LoadDJSongs(() => VirtualDJLibrary.Read(list.Value), list.ToString());
            }
            else if (_tree.SelectedNode?.Content is DJRoot)
                ClearSongs(L("Expand VirtualDJ to choose a song list."));
            else if (_tree.SelectedNode?.Content is DjayNode djay)
                _ = LoadDJSongs(djay.Read, djay.ToString(), djay: true);
            else if (_tree.SelectedNode is { Content: DjayRoot djayRoot } djayNode)
            {
                if (djayRoot.Database is null) ClearSongs(L("No djay Pro library found."));
                else
                {
                    ClearSongs(L("Expand djay Pro to choose a song list."));
                    djayNode.IsExpanded = true;
                }
            }
            else if (_tree.SelectedNode?.Content is MixxxNode mixxx)
                _ = LoadDJSongs(() => MixxxSongLibrary.Read(mixxx.Value), mixxx.ToString(), mixxx: true);
            else if (_tree.SelectedNode is { Content: MixxxRoot or MixxxGroup } mixxxNode)
            {
                ClearSongs(L("Expand Mixxx to choose a song list."));
                mixxxNode.IsExpanded = true;
            }
            else
                ClearSongs(L("Select a folder to see its songs."));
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
        _songs.DoubleTapped += (_, e) =>
        {
            DependencyObject? target = e.OriginalSource as DependencyObject;
            while (target is not null && target is not ListViewItem)
            {
                if (target is ComboBox or ComboBoxItem) return;
                target = VisualTreeHelper.GetParent(target);
            }
            if (target is ListViewItem { Tag: string path }) _openSong?.Invoke(path);
        };
        _songs.KeyDown += (_, e) =>
        {
            DependencyObject? target = e.OriginalSource as DependencyObject;
            while (target is not null && target is not ListViewItem)
            {
                if (target is ComboBox or ComboBoxItem) return;
                target = VisualTreeHelper.GetParent(target);
            }
            if (e.Key == Windows.System.VirtualKey.Enter && _songs.SelectedItems.Count == 1
                && _songs.SelectedItem is ListViewItem { Tag: string path })
            {
                _openSong?.Invoke(path);
                e.Handled = true;
            }
        };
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
            else ClearSongs(L("Select a folder to see its songs."));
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
        _retryButton = UI.Button(L("Retry unfinished"), () => _ = RetryUnfinished());
        var actions = UI.HStack(8, _prepareButton, _cancelButton, _retryButton);
        _previousPage = UI.Button(L("Previous"), () => ChangePage(-1));
        _nextPage = UI.Button(L("Next"), () => ChangePage(1));
        var listInfo = UI.HStack(8, _status.Grow(), _previousPage, _nextPage);
        Grid.SetRow(actions, 2);
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_queueProgress, L("Preparation steps finished"));
        var preparationStatus = UI.VStack(2, _queueStatus, _queueProgress, _genreStatus);
        Grid.SetRow(preparationStatus, 3);
        Grid.SetRow(listInfo, 1);
        Grid.SetRow(_songs, 4);
        right.Children.Add(UI.HStack(8, _path.Grow(),
            new SongLightingRigMenu(_model, _ => !_model.LightingPreparationInProgress).Build()));
        right.Children.Add(listInfo);
        right.Children.Add(actions);
        right.Children.Add(preparationStatus);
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
            foreach (var row in _rows.Values.SelectMany(rows => rows)) row.Genre.Placeholder(L("Genre…"));
            _model.SongAnalysis.Changed += QueueChanged;
            _model.SongAnalysis.ProgressChanged += QueueProgressChanged;
            _model.PropertyChanged += ModelChanged;
            _model.SongLightingTarget.PropertyChanged += LightingTargetChanged;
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
            _model.SongAnalysis.ProgressChanged -= QueueProgressChanged;
            _model.PropertyChanged -= ModelChanged;
            _model.SongLightingTarget.PropertyChanged -= LightingTargetChanged;
            _model.Feed.PropertyChanged -= FeedChanged;
            _statusCancellation?.Cancel();
            _storageCancellation?.Cancel();
            _lightingCancellation?.Cancel();
            StopGenreReads();
        };
        var host = new ContentControl
        {
            HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Stretch,
            Content = root,
        };
        _openSong = path => host.Content = new SongPreviewPage(_model, path, () => host.Content = root).Build();
        host.Unloaded += (_, _) => { if (!ReferenceEquals(host.Content, root)) host.Content = root; };
        return host;
    }

    void ModelChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(AppModel.Workspace))
        {
            _lightingCancellation?.Cancel();
            _storageCancellation?.Cancel();
            _genreVersion++;
            StopGenreReads();
            _genreStatus.Text = "";
            QueueChanged();
            if (_isLoaded)
            {
                foreach (var row in _rows.Values.SelectMany(rows => rows)) row.Genre.Placeholder(L("Genre…"));
                _ = RefreshStatuses();
            }
        }
        else if (e.PropertyName is nameof(AppModel.EngineRunning) or nameof(AppModel.ShowState)
                 or nameof(AppModel.LightingPreparationInProgress))
        {
            if (_model.EngineRunning) _lightingCancellation?.Cancel();
            if (!CanPrepareBase) _storageCancellation?.Cancel();
            UpdateQueue();
            UpdateGenreAvailability();
        }
    }

    void LightingTargetChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName != nameof(SongLightingTarget.Selection)) return;
        _lightingCancellation?.Cancel();
        _statusCancellation?.Cancel();
        if (_isLoaded) _ = RefreshStatuses();
    }

    void FeedChanged(object? sender, PropertyChangedEventArgs e)
    {
        if (e.PropertyName == nameof(LiveFeed.State))
        {
            if (_model.Feed.State == FeedState.Connected) _lightingCancellation?.Cancel();
            if (!CanPrepareBase) _storageCancellation?.Cancel();
            UpdateQueue();
            UpdateGenreAvailability();
        }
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
            ClearSongs(L("Select a folder to see its songs."));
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
        if (sender is not TreeView tree || target is not TreeViewItem item) return;
        var content = tree.NodeFromContainer(item)?.Content;
        if (content is DJList dj && dj.Value.Kind != VirtualDJListKind.Directory)
        {
            var prepareList = UI.Item(L("Prepare songs in this VirtualDJ list"), () => _ = StartDJList(() => VirtualDJLibrary.Read(dj.Value)));
            var lightingList = UI.Item(L("Generate lighting for this VirtualDJ list…"), () => _ = StartDJLighting(() => VirtualDJLibrary.Read(dj.Value)));
            prepareList.IsEnabled = lightingList.IsEnabled = CanPrepare;
            var listMenu = UI.Menu(prepareList, lightingList);
            if (e.TryGetPosition(item, out var where)) listMenu.ShowAt(item, where);
            else listMenu.ShowAt(item);
            e.Handled = true;
            return;
        }
        if (content is MixxxNode mixxx)
        {
            var prepareList = UI.Item(L("Prepare songs in this Mixxx list"), () => _ = StartDJList(() => MixxxSongLibrary.Read(mixxx.Value), mixxx: true));
            var lightingList = UI.Item(L("Generate lighting for this Mixxx list…"), () => _ = StartDJLighting(() => MixxxSongLibrary.Read(mixxx.Value), mixxx: true));
            prepareList.IsEnabled = lightingList.IsEnabled = CanPrepare;
            var listMenu = UI.Menu(prepareList, lightingList);
            if (e.TryGetPosition(item, out var where)) listMenu.ShowAt(item, where);
            else listMenu.ShowAt(item);
            e.Handled = true;
            return;
        }
        if (content is DjayNode djay)
        {
            var prepareList = UI.Item(L("Prepare songs in this djay Pro list"), () => _ = StartDJList(djay.Read, djay: true));
            var lightingList = UI.Item(L("Generate lighting for this djay Pro list…"), () => _ = StartDJLighting(djay.Read, djay: true));
            prepareList.IsEnabled = lightingList.IsEnabled = CanPrepare;
            var listMenu = UI.Menu(prepareList, lightingList);
            if (e.TryGetPosition(item, out var where)) listMenu.ShowAt(item, where);
            else listMenu.ShowAt(item);
            e.Handled = true;
            return;
        }
        if (content is not Folder folder) return;
        var favorite = _favoritesReady && _favoriteStore.Contains(_favorites, folder.Value.Path);
        var action = UI.Item(favorite ? L("Remove from favourites") : L("Add to favourites"),
            () => ChangeFavorite(folder.Value.Path, !favorite));
        action.IsEnabled = _favoritesReady;
        var prepare = UI.Item(L("Prepare songs in this folder (no subfolders)"), () => _ = StartFolder(folder.Value.Path));
        var lightingFolder = UI.Item(L("Generate lighting for this folder (no subfolders)…"), () => _ = StartFolderLighting(folder.Value.Path));
        prepare.IsEnabled = lightingFolder.IsEnabled = CanPrepare;
        var menu = UI.Menu(action, prepare, lightingFolder);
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
        var open = UI.Item(L("Open song preview"), () =>
        {
            if (_songs.SelectedItem is ListViewItem { Tag: string path }) _openSong?.Invoke(path);
        });
        open.IsEnabled = _songs.SelectedItems.Count == 1 && item.Tag is string;
        menu.Items.Insert(0, open);
        menu.Items.Insert(1, UI.Separator());
        if (e.TryGetPosition(item, out var point)) menu.ShowAt(item, point);
        else menu.ShowAt(item);
        e.Handled = true;
    }

    static readonly SongPreparationKind[] Both = [SongPreparationKind.Audio, SongPreparationKind.Instruments];

    bool CanPrepareBase => _model.Workspace is not null && !_model.EngineRunning
        && _model.Feed.State != FeedState.Connected && !_model.SongAnalysis.IsRunning
        && !_model.LightingPreparationInProgress;
    bool CanPrepare => CanPrepareBase && _storageCancellation is null;
    bool CanPrepareSelected => CanPrepare && _songs.SelectedItems.OfType<ListViewItem>().Any(item => item.Tag is string);

    MenuFlyout PreparationMenu(bool includeDownload)
    {
        var all = UI.Item(L("Analyse audio and separate instruments"), () => _ = StartSelected(Both));
        var audio = UI.Item(L("Analyse selected audio"), () => _ = StartSelected([SongPreparationKind.Audio]));
        var instruments = UI.Item(L("Separate selected instruments"), () => _ = StartSelected([SongPreparationKind.Instruments]));
        var lighting = UI.Item(L("Generate lighting for selected songs…"), () => _ = StartSelectedLighting());
        var errors = UI.Item(L("View preparation errors…"), () => _ = ShowPreparationErrors());
        var lightingErrors = UI.Item(L("View lighting preparation errors…"), () => _ = ShowLightingErrors());
        var retryLighting = UI.Item(L("Retry failed lighting preparation…"), () => _ = RetryLighting());
        all.IsEnabled = audio.IsEnabled = instruments.IsEnabled = CanPrepareSelected;
        lighting.IsEnabled = CanPrepareSelected;
        errors.IsEnabled = _model.SongAnalysis.Workspace == _model.Workspace
            && _model.SongAnalysis.Items.Any(item => item.State == SongAnalysisState.Failed);
        lightingErrors.IsEnabled = _lightingFailures.Count > 0 && _lightingFailuresWorkspace == _model.Workspace;
        retryLighting.IsEnabled = CanPrepare && lightingErrors.IsEnabled;
        return UI.Menu(all, audio, instruments, lighting, includeDownload ? UI.Separator() : null,
            includeDownload ? UI.Item(L("Download instrument model…"), () => _ = DownloadModel()) : null,
            includeDownload ? errors : null, includeDownload ? lightingErrors : null, includeDownload ? retryLighting : null);
    }

    async Task StartSelected(SongPreparationKind[] kinds)
    {
        if (!CanPrepareSelected || _model.Workspace is not { } workspace) return;
        var rows = _songs.SelectedItems.OfType<ListViewItem>().ToList();
        var selected = rows.Select(row => row.Tag).OfType<string>().ToList();
        if (selected.Count > 0)
        {
            if (rows.Count > selected.Count)
                _status.Text = L("{0} selected tracks unavailable or unsupported; they were not queued.", rows.Count - selected.Count);
            await StartPreparation(workspace, selected, kinds);
        }
    }

    async Task StartSelectedLighting()
    {
        if (!CanPrepareSelected) return;
        var rows = _songs.SelectedItems.OfType<ListViewItem>().ToArray();
        var files = rows.Select(row => row.Tag).OfType<string>().ToArray();
        if (rows.Length > files.Length)
            _status.Text = L("{0} selected tracks unavailable or unsupported; they were not queued.", rows.Length - files.Length);
        await StartLighting(files);
    }

    async Task StartFolderLighting(string path)
    {
        if (!CanPrepare || _model.Workspace is not { } workspace) return;
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (!_isLoaded || !CanPrepare || workspace != _model.Workspace) return;
            if (files.Count == 0) _treeStatus.Text = L("No supported audio files in this folder.");
            else await StartLighting(files);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            _treeStatus.Text = L("Could not read this folder: {0}", e.Message);
        }
    }

    async Task StartDJLighting(Func<VirtualDJContents> read, bool mixxx = false, bool djay = false)
    {
        if (!CanPrepare || _model.Workspace is not { } workspace) return;
        try
        {
            var contents = await Task.Run(read);
            if (!_isLoaded || !CanPrepare || workspace != _model.Workspace) return;
            if (contents.IsFilter)
            {
                _treeStatus.Text = L("VirtualDJ filter folders are dynamic searches and aren't supported yet.");
                return;
            }
            var files = contents.Tracks.Where(track => track.State == VirtualDJTrackState.Ready)
                .Select(track => track.Path).OfType<string>().ToArray();
            var skipped = contents.Tracks.Count - files.Length;
            if (files.Length == 0) _treeStatus.Text = djay ? L("No available local songs in this djay Pro list.")
                : mixxx ? L("No available songs in this Mixxx list.") : L("No available songs in this VirtualDJ list.");
            else
            {
                _treeStatus.Text = skipped == 0 ? "" : L("{0} unavailable or unsupported tracks were not queued.", skipped);
                await StartLighting(files);
            }
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or System.Security.SecurityException
                                  or System.Xml.XmlException or System.Text.DecoderFallbackException or SqliteException)
        {
            _treeStatus.Text = djay ? L("Could not read the djay Pro library: {0}", e.Message)
                : mixxx ? L("Could not read this Mixxx list: {0}", e.Message) : L("Could not read this VirtualDJ list: {0}", e.Message);
        }
    }

    async Task StartLighting(IReadOnlyList<string> paths)
    {
        if (!CanPrepare || _model.Workspace is not { } workspace || _prepareButton?.XamlRoot is not { } root) return;
        if (_model.SongLightingTarget.Selection.Rig.Length == 0 || _model.SongLightingTarget.Selection.Set.Length == 0)
        {
            _preparationNotice = L("Choose a set and rig before generating lighting.");
            UpdateQueue();
            return;
        }
        if (!_model.BeginLightingPreparation()) return;
        using var cancellation = new CancellationTokenSource();
        _lightingCancellation = cancellation;
        _lightingFailures = [];
        _lightingFailuresWorkspace = workspace;
        _preparationNotice = null;
        _lightingDone = 0;
        _lightingTotal = paths.Count;
        var selection = _model.SongLightingTarget.Selection;
        var activity = _model.BeginSongActivity(L("Preparing song lighting…"));
        void Progress(int index, int total, string path)
        {
            if (workspace != _model.Workspace || selection != _model.SongLightingTarget.Selection
                || _model.EngineRunning || _model.Feed.State == FeedState.Connected)
                cancellation.Cancel();
            _lightingDone = index - 1;
            _lightingTotal = total;
            _lightingMessage = L("Preparing lighting {0} of {1}: {2}", index, total, System.IO.Path.GetFileName(path));
            UpdateQueue();
        }
        try
        {
            var inspecting = new SongPreparationDialog(root, L("Checking song lighting"), paths, cancellation.Cancel,
                autoCloseSuccess: true);
            var checkedFailures = new List<SongLightingFailure>();
            var inspection = await inspecting.Run(view => SongLightingBatch.Inspect(workspace, paths, selection,
                (index, total, path) => { Progress(index, total, path); view.Start(path, L("Checking song lighting")); },
                cancellation.Token, (path, error) =>
                {
                    view.Set(path, error is null ? SongAnalysisState.Complete : SongAnalysisState.Failed, error ?? "");
                    if (error is not null)
                    {
                        checkedFailures.Add(new(path, error));
                        _lightingFailures = checkedFailures.ToArray();
                    }
                }));
            _lightingFailures = inspection.Failures;
            if (inspection.Candidates.Count == 0)
            {
                _preparationNotice = L("No songs were ready for lighting generation. View lighting preparation errors for details.");
                return;
            }
            if (!_isLoaded || cancellation.IsCancellationRequested)
            {
                _preparationNotice = L("Lighting preparation stopped before generation; no shows were changed.");
                return;
            }
            var existing = inspection.Candidates.Count(candidate => candidate.Info.Revision is not null);
            var summary = L("Ready: {0}; unavailable: {1}; duplicates skipped: {2}; existing shows to replace: {3}.",
                inspection.Candidates.Count, inspection.Failures.Count, inspection.Duplicates, existing);
            var settings = await SongLightingDialog.Show(root, inspection.Candidates[0].Info.RigLabel, existing, summary: summary);
            if (settings is null || cancellation.IsCancellationRequested || !_isLoaded)
            {
                _preparationNotice = L("Lighting preparation stopped before generation; no shows were changed.");
                return;
            }
            if (workspace != _model.Workspace || selection != _model.SongLightingTarget.Selection
                || _model.EngineRunning || _model.Feed.State == FeedState.Connected)
                throw new InvalidOperationException(L("The show, set, rig or workspace changed. Try again."));
            var preparing = new SongPreparationDialog(root, L("Generating lighting…"),
                inspection.Candidates.Select(candidate => candidate.Path), cancellation.Cancel, betweenSongs: true);
            var generated = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var result = await preparing.Run(async view =>
            {
                var result = await SongLightingBatch.Generate(workspace, inspection, selection,
                settings with { Environment = _model.EngineEnvironment },
                (index, total, path) => { Progress(index, total, path); view.Start(path, L("Generating lighting…")); },
                cancellation.Token, path =>
                {
                    generated.Add(path);
                    view.Set(path, SongAnalysisState.Complete, "");
                    if (_isLoaded && workspace == _model.Workspace && selection == _model.SongLightingTarget.Selection
                        && _rows.TryGetValue(path, out var rows))
                        foreach (var row in rows) row.ShowGenerated(settings.Regular, settings.Timecode);
                }, (path, error) => view.Set(path, SongAnalysisState.Failed, error));
                foreach (var candidate in inspection.Candidates)
                    if (!generated.Contains(candidate.Path) && !result.Failures.Any(failure => failure.Path == candidate.Path))
                        view.Set(candidate.Path, SongAnalysisState.Cancelled, "");
                return result;
            });
            _lightingFailures = result.Failures;
            _preparationNotice = result.Stopped
                ? L("Lighting preparation stopped: {0} saved, {1} skipped or failed. Check preparation errors before retrying.", result.Completed, result.Failures.Count)
                : L("Lighting preparation finished: {0} saved, {1} skipped or failed.",
                    result.Completed, result.Failures.Count);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested)
        {
            _preparationNotice = L("Lighting preparation stopped before generation; no shows were changed.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            _preparationNotice = L("Could not prepare song lighting: {0}", e.Message);
        }
        finally
        {
            _lightingCancellation = null;
            _lightingMessage = null;
            _model.EndSongActivity(activity);
            _model.EndLightingPreparation();
            UpdateQueue();
            UpdateGenreAvailability();
            if (_isLoaded) _ = RefreshStatuses();
            if (!_model.Updates.IsBusy()) _model.Updates.BecameIdle();
        }
    }

    async Task ShowLightingErrors()
    {
        if (_lightingFailures.Count == 0 || _lightingFailuresWorkspace != _model.Workspace
            || _prepareButton?.XamlRoot is not { } root) return;
        var text = L("A failed generation may already have saved. Open Generate lighting for the song to check before trying again.")
            + "\n\n" + string.Join("\n\n", _lightingFailures.Select(item => item.Path + "\n" + item.Error));
        await Dialogs.Show(new ContentDialog
        {
            XamlRoot = root, Title = L("Lighting preparation errors"),
            Content = new ScrollViewer { MaxHeight = 400, Content = UI.Text(text, Font.Callout).Wrap().Selectable() },
            CloseButtonText = L("Close"),
        });
    }

    async Task RetryLighting()
    {
        if (!CanPrepare || _lightingFailuresWorkspace != _model.Workspace || _lightingFailures.Count == 0) return;
        var paths = _lightingFailures.Select(failure => failure.Path).ToArray();
        await StartLighting(paths);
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
            else { _treeStatus.Text = ""; await StartPreparation(workspace, files, Both); }
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            _treeStatus.Text = L("Could not read this folder: {0}", e.Message);
        }
    }

    async Task StartDJList(Func<VirtualDJContents> read, bool mixxx = false, bool djay = false)
    {
        if (!CanPrepare || _model.Workspace is not { } workspace) return;
        try
        {
            var contents = await Task.Run(read);
            if (!CanPrepare || workspace != _model.Workspace)
            {
                _treeStatus.Text = L("Song preparation could not start because the show or workspace changed.");
                return;
            }
            if (contents.IsFilter)
            {
                _treeStatus.Text = L("VirtualDJ filter folders are dynamic searches and aren't supported yet.");
                return;
            }
            var files = contents.Tracks.Where(track => track.State == VirtualDJTrackState.Ready)
                .Select(track => track.Path).OfType<string>().ToList();
            var skipped = contents.Tracks.Count - files.Count;
            if (files.Count == 0) _treeStatus.Text = djay ? L("No available local songs in this djay Pro list.")
                : mixxx ? L("No available songs in this Mixxx list.") : L("No available songs in this VirtualDJ list.");
            else
            {
                _treeStatus.Text = skipped == 0 ? "" : L("{0} unavailable or unsupported tracks were not queued.", skipped);
                await StartPreparation(workspace, files, Both);
            }
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or System.Security.SecurityException
                                  or System.Xml.XmlException or System.Text.DecoderFallbackException or SqliteException)
        {
            _treeStatus.Text = djay ? L("Could not read the djay Pro library: {0}", e.Message)
                : mixxx ? L("Could not read this Mixxx list: {0}", e.Message) : L("Could not read this VirtualDJ list: {0}", e.Message);
        }
    }

    async Task StartPreparation(Workspace workspace, IReadOnlyList<string> paths, SongPreparationKind[] kinds,
        HashSet<string>? retryInstruments = null)
    {
        if (!CanPrepare || _prepareButton?.XamlRoot is not { } root) return;
        var files = paths.Distinct(StringComparer.OrdinalIgnoreCase).ToList();
        if (files.Count == 0) return;
        using var source = new CancellationTokenSource();
        _storageCancellation = source;
        _preparationNotice = null;
        UpdateQueue();
        UpdateGenreAvailability();
        try
        {
            var estimate = await SongStorageEstimate.Read(workspace, files, source.Token);
            if (source.IsCancellationRequested || !_isLoaded || !CanPrepareBase || workspace != _model.Workspace) return;
            var text = L("Preparing {0} unique songs.", files.Count);
            if (kinds.Contains(SongPreparationKind.Instruments))
            {
                var (known, unknown) = estimate.InstrumentTotals(retryInstruments);
                text += "\n\n" + L("Estimated additional instrument cache: {0}.", StorageSize(known));
                if (unknown > 0)
                    text += "\n" + L("Instrument storage could not be estimated for {0} songs; their durations are unavailable.", unknown);
                if (estimate.FreeBytes is long free && known > free)
                    text += "\n" + L("The estimated instrument cache alone exceeds the available space.");
            }
            text += estimate.FreeBytes is long bytes
                ? "\n\n" + L("Available on the cache drive: {0}.", StorageSize(bytes))
                : "\n\n" + L("Available cache space could not be checked: {0}", estimate.FreeError ?? "");
            text += "\n\n" + L("Audio analysis, decoded copies, temporary files and model downloads need additional space. These figures are estimates, not a guarantee.");
            var errors = estimate.Files.Where(file => !string.IsNullOrWhiteSpace(file.Error)).ToList();
            if (errors.Count > 0)
            {
                text += "\n\n" + L("Could not fully check {0} songs:", errors.Count);
                foreach (var file in errors.Take(3)) text += "\n" + file.Path + ": " + file.Error;
                if (errors.Count > 3) text += "\n" + L("And {0} more.", errors.Count - 3);
            }
            var answer = await Dialogs.Show(new ContentDialog
            {
                XamlRoot = root, Title = L("Preparation storage"),
                Content = new ScrollViewer { MaxHeight = 400, Content = UI.Text(text, Font.Callout).Wrap().Selectable() },
                PrimaryButtonText = L("Start preparation"), CloseButtonText = L("Cancel"),
                DefaultButton = ContentDialogButton.Close,
            });
            if (answer != ContentDialogResult.Primary || source.IsCancellationRequested || !_isLoaded) return;
            if (!CanPrepareBase || workspace != _model.Workspace
                || (retryInstruments is not null && !_model.SongAnalysis.CanRetry))
            {
                _preparationNotice = L("Song preparation could not start because the show or workspace changed.");
                return;
            }
            await SongPreparationDialog.RunQueue(root, _model.SongAnalysis,
                retryInstruments is null ? files : _model.SongAnalysis.Items.Select(item => item.Path).ToArray(), () =>
            {
                if (retryInstruments is null) _model.SongAnalysis.Start(workspace, files, kinds);
                else _model.SongAnalysis.RetryUnfinished();
            });
        }
        catch (OperationCanceledException) when (source.IsCancellationRequested)
        {
            _preparationNotice = L("Storage check cancelled; no songs were queued.");
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            _preparationNotice = L("Could not check preparation storage: {0}", e.Message);
        }
        finally
        {
            _storageCancellation = null;
            UpdateQueue();
            UpdateGenreAvailability();
        }
    }

    static string StorageSize(decimal bytes) => bytes >= 1_000_000_000
        ? L("{0} GB", (bytes / 1_000_000_000).ToString("0.00"))
        : L("{0} MB", (bytes / 1_000_000).ToString("0.00"));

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
        await SongPreparationDialog.RunQueue(root, _model.SongAnalysis, [""],
            () => _model.SongAnalysis.DownloadModel(workspace));
    }

    void StopAnalysis()
    {
        if (_lightingCancellation is { } lighting)
        {
            lighting.Cancel();
            _lightingMessage = L("Stopping lighting preparation after the current song…");
            UpdateQueue();
        }
        else if (_storageCancellation is { } storage) storage.Cancel();
        else _model.SongAnalysis.StopAndWait();
    }

    async Task RetryUnfinished()
    {
        var queue = _model.SongAnalysis;
        if (!CanPrepare || queue.Workspace is not { } workspace || workspace != _model.Workspace || !queue.CanRetry) return;
        var unfinished = queue.Items.Where(item => item.State is SongAnalysisState.Failed or SongAnalysisState.Cancelled).ToList();
        if (unfinished.All(item => item.Kind == SongPreparationKind.ModelDownload))
        {
            if (_prepareButton?.XamlRoot is { } root)
                await SongPreparationDialog.RunQueue(root, queue, [""], queue.RetryUnfinished);
            return;
        }
        var instruments = unfinished.Where(item => item.Kind == SongPreparationKind.Instruments)
            .Select(item => item.Path).ToHashSet(StringComparer.OrdinalIgnoreCase);
        await StartPreparation(workspace, unfinished.Select(item => item.Path).ToList(),
            unfinished.Select(item => item.Kind).Distinct().ToArray(), instruments);
    }

    async Task ShowPreparationErrors()
    {
        var queue = _model.SongAnalysis;
        if (_prepareButton?.XamlRoot is not { } root || queue.Workspace != _model.Workspace) return;
        var failures = queue.Items.Where(item => item.State == SongAnalysisState.Failed).ToArray();
        if (failures.Length == 0) return;
        var text = string.Join("\n\n", failures.Select(item =>
        {
            var name = item.Kind == SongPreparationKind.ModelDownload ? L("Instrument model")
                : item.Path + " — "
                  + (item.Kind == SongPreparationKind.Audio ? L("Audio analysis") : L("Instruments"));
            return name + "\n" + DisplayError(item.Error);
        }));
        await Dialogs.Show(new ContentDialog
        {
            XamlRoot = root, Title = L("Preparation errors"),
            Content = new ScrollViewer { MaxHeight = 400, Content = UI.Text(text, Font.Callout).Wrap() },
            CloseButtonText = L("Close"),
        });
    }

    void QueueProgressChanged()
    {
        var queue = _model.SongAnalysis;
        if (queue.Workspace != _model.Workspace) return;
        if (queue.Items.FirstOrDefault(item => item.State == SongAnalysisState.Running) is { } current
            && _rows.TryGetValue(current.Path, out var rows))
            foreach (var row in rows) row.SetProgress(current);
        UpdateQueue();
    }

    void QueueChanged()
    {
        var queue = _model.SongAnalysis;
        if (queue.IsRunning) _preparationNotice = null;
        var finished = _queueWasRunning && !queue.IsRunning && _isLoaded;
        var entries = queue.Workspace == _model.Workspace
            ? queue.Items.GroupBy(item => item.Path, StringComparer.OrdinalIgnoreCase)
                .ToDictionary(group => group.Key, group => group.ToDictionary(item => item.Kind), StringComparer.OrdinalIgnoreCase)
            : new Dictionary<string, Dictionary<SongPreparationKind, SongAnalysisItem>>(StringComparer.OrdinalIgnoreCase);
        foreach (var (path, rows) in _rows)
            foreach (var row in rows) row.SetJobs(entries.GetValueOrDefault(path), queue.IsRunning);
        _queueWasRunning = queue.IsRunning;
        if (finished) _ = RefreshStatuses();
        UpdateQueue();
        UpdateGenreAvailability(refreshOnResume: !finished);
    }

    void UpdateQueue()
    {
        if (_prepareButton is null || _cancelButton is null || _retryButton is null) return;
        var queue = _model.SongAnalysis;
        _prepareButton.IsEnabled = CanPrepare;
        _cancelButton.IsEnabled = queue.IsRunning || _storageCancellation is not null || _lightingCancellation is not null;
        _retryButton.IsEnabled = CanPrepare && queue.Workspace == _model.Workspace && queue.CanRetry;
        if (_lightingCancellation is not null)
        {
            _queueProgress.Visibility = Visibility.Collapsed;
            _queueProgress.Maximum = Math.Max(1, _lightingTotal);
            _queueProgress.Value = Math.Min(_lightingDone, _lightingTotal);
            _queueStatus.Text = _lightingMessage ?? L("Preparing song lighting…");
            return;
        }
        var current = queue.Items.FirstOrDefault(item => item.State == SongAnalysisState.Running);
        var done = queue.Items.Count(item => item.State == SongAnalysisState.Complete);
        var failures = queue.Items.Where(item => item.State == SongAnalysisState.Failed).ToList();
        _queueProgress.Visibility = Visibility.Collapsed;
        _queueProgress.Maximum = Math.Max(1, queue.Items.Count);
        _queueProgress.Value = done + failures.Count;
        var downloadingModel = queue.Items.Count == 1 && queue.Items[0].Kind == SongPreparationKind.ModelDownload;
        if (_storageCancellation is not null)
            _queueStatus.Text = L("Checking preparation storage…");
        else if (queue.StopError is { Length: > 0 } error)
            _queueStatus.Text = L("Could not stop song preparation: {0}. Try again; a new show cannot start until it stops.", error);
        else if (queue.IsRunning && queue.StopRequested)
            _queueStatus.Text = L("Stopping song preparation…");
        else if (queue.IsRunning && current?.Kind == SongPreparationKind.ModelDownload)
            _queueStatus.Text = L("Downloading the instrument model…");
        else if (queue.IsRunning && current is not null)
            _queueStatus.Text = L("Preparing step {0} of {1}: {2} — {3}", done + failures.Count + 1, queue.Items.Count,
                System.IO.Path.GetFileName(current.Path), current.Kind == SongPreparationKind.Audio ? L("Audio analysis") : L("Instruments"))
                + "\n" + Formatting.SongPreparationStage(current);
        else if (queue.IsRunning)
            _queueStatus.Text = L("Starting song preparation…");
        else if (_model.EngineRunning || _model.Feed.State == FeedState.Connected)
            _queueStatus.Text = L("Stop the show before preparing songs.");
        else if (_preparationNotice is { Length: > 0 } notice)
            _queueStatus.Text = notice;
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
        var untagged = queue.Items.Where(item => item.Untagged).Select(item => item.Path)
            .Distinct(StringComparer.OrdinalIgnoreCase).Count();
        if (!queue.IsRunning && untagged > 0)
            _queueStatus.Text += " " + L("{0} songs could not be given a song ID; their choices and caches are lost if the file is moved or edited.", untagged);
        if (!queue.IsRunning && failures.LastOrDefault() is { } failed)
            _queueStatus.Text += downloadingModel
                ? " " + DisplayError(failed.Error)
                : " " + L("Last error in {0}: {1}", System.IO.Path.GetFileName(failed.Path), DisplayError(failed.Error));
    }

    internal static string DisplayError(string? error) => error switch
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

    static TreeViewNode DJNode(VirtualDJList list, bool source = false)
    {
        var label = !source ? list.Name : list.DriveRoot is { } drive
            ? L("Drive {0} database", drive) : list.Name switch
            {
                "Main database" => L("Main database"),
                "Virtual folders" => L("Virtual folders"),
                "Playlists" => L("Playlists"),
                "My Lists" => L("My Lists"),
                "History" => L("History"),
                _ => list.Name,
            };
        var node = new TreeViewNode { Content = new DJList(list, label) };
        if (list.Kind == VirtualDJListKind.Directory)
            node.Children.Add(new TreeViewNode { Content = L("Loading folders…") });
        return node;
    }

    void ClearSongs(string message)
    {
        _statusCancellation?.Cancel();
        StopGenreReads();
        _genreStatus.Text = "";
        ++_selectionVersion;
        _path.Text = "";
        _songCount = _unavailableCount = 0;
        _tracks = [];
        _page = 0;
        _rows.Clear();
        _songs.ItemsSource = null;
        _status.Text = message;
        UpdatePageButtons();
    }

    async Task LoadRoots()
    {
        var version = ++_rootsVersion;
        ClearSongs(L("Select a folder to see its songs."));
        _treeStatus.Text = L("Loading folders…");
        try
        {
            var (drives, lists) = await Task.Run(() =>
            {
                var drives = SongBrowser.Drives();
                return (drives, VirtualDJLibrary.Sources(VirtualDJStreams.Home(), drives.Select(d => d.Path)));
            });
            if (version != _rootsVersion) return;
            _tree.RootNodes.Clear();
            var dj = new TreeViewNode { Content = new DJRoot() };
            foreach (var list in lists) dj.Children.Add(DJNode(list, source: true));
            if (lists.Count == 0) dj.Children.Add(new TreeViewNode { Content = L("No VirtualDJ library found.") });
            _tree.RootNodes.Add(dj);
            var database = MixxxSongLibrary.FindDatabase();
            var mixxx = new TreeViewNode { Content = new MixxxRoot(database) };
            mixxx.Children.Add(new TreeViewNode { Content = database is null ? L("No Mixxx library found.") : L("Loading folders…") });
            _tree.RootNodes.Add(mixxx);
            var djayDatabase = DjaySongLibrary.FindDatabase();
            var djay = new TreeViewNode { Content = new DjayRoot(djayDatabase) };
            if (djayDatabase is not null) djay.Children.Add(new TreeViewNode { Content = L("Loading folders…") });
            _tree.RootNodes.Add(djay);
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

    async Task LoadDJFolders(TreeViewNode node)
    {
        if (node.Content is not DJList folder || folder.Value.Kind != VirtualDJListKind.Directory) return;
        var version = ++folder.Version;
        var roots = _rootsVersion;
        _treeStatus.Text = L("Loading folders…");
        if (!folder.Loaded) node.Children[0].Content = L("Loading folders…");
        try
        {
            var lists = await Task.Run(() => VirtualDJLibrary.Children(folder.Value.Path));
            if (version != folder.Version || roots != _rootsVersion) return;
            var old = node.Children.ToList();
            foreach (var list in lists) node.Children.Add(DJNode(list));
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

    async Task LoadMixxx(TreeViewNode node)
    {
        if (node.Content is not MixxxRoot { Database: { } database } root) return;
        var version = ++root.Version;
        var roots = _rootsVersion;
        _treeStatus.Text = L("Loading folders…");
        try
        {
            var lists = await Task.Run(() => MixxxSongLibrary.Lists(database));
            if (version != root.Version || roots != _rootsVersion) return;
            node.Children.Clear();
            foreach (var list in lists.Where(list => list.Kind == MixxxListKind.Library))
                node.Children.Add(new TreeViewNode { Content = new MixxxNode(list, L("Library")) });
            foreach (var (kind, label) in new[] { (MixxxListKind.Playlist, L("Playlists")), (MixxxListKind.Crate, L("Crates")) })
            {
                var group = new TreeViewNode { Content = new MixxxGroup(label) };
                foreach (var list in lists.Where(list => list.Kind == kind))
                    group.Children.Add(new TreeViewNode { Content = new MixxxNode(list, list.Name) });
                node.Children.Add(group);
            }
            root.Loaded = true;
            _treeStatus.Text = "";
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException or SqliteException)
        {
            if (version != root.Version || roots != _rootsVersion) return;
            node.Children[0].Content = L("Could not load folders. Collapse and expand to retry.");
            _treeStatus.Text = L("Could not read the Mixxx library: {0}", e.Message);
        }
    }

    async Task LoadDjay(TreeViewNode node)
    {
        if (node.Content is not DjayRoot { Database: { } database } root) return;
        var version = ++root.Version;
        var roots = _rootsVersion;
        _treeStatus.Text = L("Loading folders…");
        try
        {
            var playlists = await Task.Run(() => DjaySongLibrary.Playlists(database));
            if (version != root.Version || roots != _rootsVersion) return;
            node.Children.Clear();
            node.Children.Add(new TreeViewNode { Content = new DjayNode(database) });
            foreach (var list in playlists) node.Children.Add(new TreeViewNode { Content = new DjayNode(database, list) });
            root.Loaded = true;
            _treeStatus.Text = "";
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException
                                  or System.Security.SecurityException or SqliteException)
        {
            if (version != root.Version || roots != _rootsVersion) return;
            node.Children[0].Content = L("Could not load folders. Collapse and expand to retry.");
            _treeStatus.Text = L("Could not read the djay Pro library: {0}", e.Message);
        }
    }

    async Task LoadSongs(string path)
    {
        _statusCancellation?.Cancel();
        StopGenreReads();
        _genreStatus.Text = "";
        var version = ++_selectionVersion;
        _path.Text = path;
        _songCount = _unavailableCount = 0;
        _tracks = [];
        _page = 0;
        UpdatePageButtons();
        _rows.Clear();
        _songs.ItemsSource = null;
        _status.Text = L("Loading songs…");
        var activity = _model.BeginSongActivity(L("Loading songs…"));
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (version != _selectionVersion) return;
            ShowSongs(files.Select(file => new VirtualDJTrack(System.IO.Path.GetFileName(file), file, file,
                VirtualDJTrackState.Ready)).ToList(), paginate: false);
            QueueChanged();
            if (files.Count > 0) await RefreshStatuses();
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version == _selectionVersion) _status.Text = L("Could not read this folder: {0}", e.Message);
        }
        finally { _model.EndSongActivity(activity); }

    }

    async Task LoadDJSongs(Func<VirtualDJContents> read, string label, bool mixxx = false, bool djay = false)
    {
        _statusCancellation?.Cancel();
        StopGenreReads();
        _genreStatus.Text = "";
        var version = ++_selectionVersion;
        _path.Text = label;
        _songCount = _unavailableCount = 0;
        _tracks = [];
        _page = 0;
        UpdatePageButtons();
        _rows.Clear();
        _songs.ItemsSource = null;
        _status.Text = L("Loading songs…");
        var activity = _model.BeginSongActivity(L("Loading songs…"));
        try
        {
            var contents = await Task.Run(read);
            if (version != _selectionVersion) return;
            if (contents.IsFilter)
            {
                _status.Text = L("VirtualDJ filter folders are dynamic searches and aren't supported yet.");
                return;
            }
            ShowSongs(contents.Tracks);
            QueueChanged();
            if (_rows.Count > 0) await RefreshStatuses();
        }
        catch (Exception e) when (e is IOException or InvalidDataException or UnauthorizedAccessException or System.Security.SecurityException
                                  or System.Xml.XmlException or System.Text.DecoderFallbackException or SqliteException)
        {
            if (version == _selectionVersion) _status.Text = djay ? L("Could not read the djay Pro library: {0}", e.Message)
                : mixxx ? L("Could not read this Mixxx list: {0}", e.Message)
                : L("Could not read this VirtualDJ list: {0}", e.Message);
        }
        finally { _model.EndSongActivity(activity); }
    }

    void ShowSongs(IReadOnlyList<VirtualDJTrack> tracks, bool paginate = true)
    {
        _tracks = tracks;
        _page = 0;
        _pageSize = paginate ? SongsPerPage : Math.Max(SongsPerPage, tracks.Count);
        _songCount = tracks.Count;
        _unavailableCount = tracks.Count(track => track.State != VirtualDJTrackState.Ready);
        ShowPage();
    }

    void ShowPage()
    {
        _rows.Clear();
        var items = new List<ListViewItem>();
        foreach (var track in _tracks.Skip(_page * _pageSize).Take(_pageSize))
        {
            var row = new SongRow(track);
            items.Add(row.Item);
            if (track is { State: VirtualDJTrackState.Ready, Path: { } path })
            {
                SetupGenre(row.Genre, path);
                if (!_rows.TryGetValue(path, out var rows)) _rows[path] = rows = [];
                rows.Add(row);
            }
        }
        _songs.ItemsSource = items;
        UpdateSongCount();
        UpdatePageButtons();
    }

    void SetupGenre(SongGenrePicker picker, string path)
    {
        var busy = false;
        picker.Control.DropDownOpened += (_, _) => { if (picker.Snapshot is null) _ = ReadGenre(); };
        picker.Changed += () => _ = SaveGenre();

        async Task ReadGenre()
        {
            if (busy) return;
            if (_model.Workspace is not { } workspace)
            {
                _treeStatus.Text = L("Choose an engine workspace to edit the song's genre.");
                return;
            }
            busy = true;
            picker.Placeholder(L("Loading…"));
            var revision = picker.Revision;
            var selection = _selectionVersion;
            var genreVersion = _genreVersion;
            var retry = false;
            try
            {
                var result = await SongGenre.Read(workspace, path);
                if (!_isLoaded || selection != _selectionVersion || revision != picker.Revision) return;
                if (genreVersion != _genreVersion) { retry = true; return; }
                if (_model.Workspace == workspace) picker.SetSnapshot(result);
                else
                {
                    picker.Placeholder(L("Genre…"));
                    _treeStatus.Text = L("The workspace changed. Choose the genre again.");
                }
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                      or InvalidOperationException or JsonException)
            {
                if (_isLoaded && selection == _selectionVersion && revision == picker.Revision)
                {
                    picker.Placeholder(L("Genre…"));
                    _treeStatus.Text = L("Could not read the song's genre: {0}", e.Message);
                }
            }
            finally
            {
                busy = false;
                if (retry && _isLoaded && selection == _selectionVersion) _ = ReadGenre();
            }
        }

        async Task SaveGenre()
        {
            if (busy || !picker.Dirty || picker.Snapshot is not { } snapshot || _model.Workspace is not { } workspace) return;
            var choice = picker.Selected;
            busy = true;
            picker.Control.IsEnabled = false;
            var activity = _model.BeginSongActivity(L("Saving song genre…"));
            try
            {
                var saved = await SongGenre.Change(workspace, path, choice, snapshot);
                if (_model.Workspace != workspace)
                {
                    picker.Placeholder(L("Genre…"));
                    _treeStatus.Text = L("The workspace changed after the genre was saved.");
                    return;
                }
                _genreVersion++;
                StopGenreReads();
                picker.SetSnapshot(saved);
                foreach (var other in _rows.Values.SelectMany(rows => rows))
                    if (!ReferenceEquals(other.Genre, picker)) other.Genre.OfferChoice(saved);
                if (_isLoaded) StartGenreReads(missingOnly: true);
                _treeStatus.Text = L("Genre saved. The new genre applies when the show is restarted.");
            }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                      or InvalidOperationException or JsonException)
            {
                picker.SetSnapshot(snapshot);
                _treeStatus.Text = L("Could not save the song's genre: {0}", e.Message);
                if (_isLoaded) _ = RefreshStatuses();
            }
            finally { _model.EndSongActivity(activity); busy = false; picker.Control.IsEnabled = true; }
        }
    }

    void ChangePage(int change)
    {
        var page = _page + change;
        if (page < 0 || (long)page * _pageSize >= _songCount) return;
        _statusCancellation?.Cancel();
        StopGenreReads();
        ++_selectionVersion;
        _page = page;
        ShowPage();
        QueueChanged();
        if (_rows.Count > 0) _ = RefreshStatuses();
    }

    void UpdatePageButtons()
    {
        if (_previousPage is null || _nextPage is null) return;
        var multiple = _songCount > _pageSize;
        _previousPage.Visibility = _nextPage.Visibility = multiple ? Visibility.Visible : Visibility.Collapsed;
        _previousPage.IsEnabled = _page > 0;
        _nextPage.IsEnabled = (long)(_page + 1) * _pageSize < _songCount;
    }

    void UpdateSongCount()
    {
        _status.Text = _songCount == 0 ? L("No songs in this list or folder.")
            : _songCount == 1 ? L("1 song") : L("{0} songs", _songCount);
        if (_songCount > _pageSize)
        {
            _status.Text += " " + L("(showing {0}–{1})", _page * _pageSize + 1,
                Math.Min((long)(_page + 1) * _pageSize, _songCount));
            _status.Text += " " + L("Selection applies to this page.");
        }
        if (_unavailableCount > 0)
            _status.Text += " " + L("{0} unavailable or unsupported; each one says why.", _unavailableCount);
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
        foreach (var row in _rows.Values.SelectMany(rows => rows)) row.ForgetLightingStatus();
        if (_model.Workspace is not { } workspace)
        {
            _status.Text = L("Choose an engine workspace to check song cache status.");
            ShowStatuses(files.Select(f => new SongPreparationStatus(f, "error", "error", null)));
            return;
        }
        try
        {
            var statuses = await SongPreparationStatuses.Read(workspace, workspace.Environment, files, cancellation,
                _model.SongLightingTarget.Selection, row =>
                {
                    if (_isLoaded && version == _selectionVersion && !cancellation.IsCancellationRequested
                        && workspace == _model.Workspace) ShowStatuses([row]);
                });
            if (version != _selectionVersion || cancellation.IsCancellationRequested || workspace != _model.Workspace) return;
            ShowStatuses(statuses);
            UpdateSongCount();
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
        finally
        {
            if (_isLoaded && version == _selectionVersion && !cancellation.IsCancellationRequested && workspace == _model.Workspace)
                StartGenreReads();
        }
    }

    bool GenreReadsPaused => _model.EngineRunning || _model.Feed.State == FeedState.Connected
        || _model.SongAnalysis.IsRunning || _storageCancellation is not null || _model.LightingPreparationInProgress;

    void UpdateGenreAvailability(bool refreshOnResume = true)
    {
        if (!_isLoaded) return;
        var paused = GenreReadsPaused;
        if (paused == _genresPaused) return;
        _genresPaused = paused;
        if (paused)
        {
            StopGenreReads();
            if (_rows.Count > 0) _genreStatus.Text = L("Genre loading is paused during a show or song preparation.");
        }
        else if (refreshOnResume && _rows.Count > 0) _ = RefreshStatuses();
    }

    void StopGenreReads()
    {
        var source = _genreCancellation;
        _genreCancellation = null;
        if (source is null) return;
        source.Cancel();
        source.Dispose();
    }

    void StartGenreReads(bool missingOnly = false)
    {
        StopGenreReads();
        if (!_isLoaded || _rows.Count == 0) { _genreStatus.Text = ""; return; }
        _genresPaused = GenreReadsPaused;
        if (_genresPaused)
        {
            _genreStatus.Text = L("Genre loading is paused during a show or song preparation.");
            return;
        }
        if (_model.Workspace is not { } workspace)
        {
            _genreStatus.Text = L("Choose an engine workspace to read song genres.");
            return;
        }
        var targets = _rows.Select(pair => (pair.Key, Rows: pair.Value
                .Where(row => !missingOnly || row.Genre.Snapshot is null)
                .Select(row => (Picker: row.Genre, Revision: row.Genre.Revision)).ToArray()))
            .Where(item => item.Rows.Length > 0)
            .ToDictionary(item => item.Key, item => item.Rows, StringComparer.OrdinalIgnoreCase);
        if (targets.Count == 0) { _genreStatus.Text = ""; return; }
        var source = new CancellationTokenSource();
        _genreCancellation = source;
        _genreStatus.Text = L("Loading song genres: {0} of {1}.", 0, targets.Count);
        _ = LoadGenres(workspace, _selectionVersion, source, targets);
    }

    async Task LoadGenres(Workspace workspace, int version, CancellationTokenSource source,
        Dictionary<string, (SongGenrePicker Picker, int Revision)[]> targets)
    {
        var cancellation = source.Token;
        var done = 0;
        var failed = 0;
        bool Current() => _isLoaded && version == _selectionVersion && workspace == _model.Workspace
            && ReferenceEquals(_genreCancellation, source) && !cancellation.IsCancellationRequested;
        try
        {
            await SongGenre.ReadBatch(workspace, targets.Keys.ToArray(), result =>
            {
                if (!Current()) return;
                done++;
                if (result.Error is not null) failed++;
                foreach (var (picker, revision) in targets[result.Path])
                {
                    if (result.Snapshot is { } snapshot) picker.OfferSnapshot(snapshot, revision);
                    else if (picker.Revision == revision && picker.Control.IsEnabled && !picker.Control.IsDropDownOpen
                             && !picker.Dirty)
                    {
                        picker.Placeholder(L("Genre unavailable"));
                        picker.Control.Tooltip(L("Could not read the song's genre: {0}", result.Error ?? ""));
                    }
                }
                _genreStatus.Text = L("Loading song genres: {0} of {1}.", done, targets.Count);
            }, cancellation);
            if (Current())
                _genreStatus.Text = failed == 0 ? "" : L("Could not read genres for {0} songs. Open a picker to retry.", failed);
        }
        catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception
                                  or InvalidOperationException or JsonException)
        {
            if (Current()) _genreStatus.Text = L("Could not load song genres: {0}", e.Message);
        }
        finally
        {
            if (ReferenceEquals(_genreCancellation, source))
            {
                _genreCancellation = null;
                source.Dispose();
            }
        }
    }

    void ShowStatuses(IEnumerable<SongPreparationStatus> statuses)
    {
        foreach (var status in statuses)
            if (_rows.TryGetValue(status.Path, out var rows))
                foreach (var row in rows) row.SetStatus(status);
    }

    sealed class SongRow
    {
        readonly string _title;
        readonly string _file;
        readonly string? _unavailable;
        readonly FontIcon _analysis = UI.Icon("waveform", 12), _stems = UI.Icon(Decks.Step.InstrumentsIcon, 12),
            _show = UI.Icon("lightbulb", 12), _timecode = UI.Icon("clock", 12);
        readonly Border _analysisIndicator, _stemsIndicator, _showIndicator, _timecodeIndicator;
        readonly TextBlock _progress = UI.Text("", Font.Caption).Secondary().Lines(1);
        SongPreparationStatus? _status;
        IReadOnlyDictionary<SongPreparationKind, SongAnalysisItem>? _jobs;
        bool _running;
        public ListViewItem Item { get; }
        public SongGenrePicker Genre { get; } = new();

        public SongRow(VirtualDJTrack track)
        {
            _file = track.Path ?? track.Reference;
            _title = track.Name.Length == 0 ? L("Unknown track") : track.Name;
            _unavailable = track.State switch
            {
                VirtualDJTrackState.Missing => L("File not found. Reconnect its drive or locate it in your DJ software."),
                VirtualDJTrackState.Disconnected => L("Drive {0} isn't connected. Connect it, then refresh.", track.Error ?? ""),
                VirtualDJTrackState.Unavailable => L("The file cannot be accessed: {0}", track.Error ?? ""),
                VirtualDJTrackState.Unsupported when track.Error == "streaming" || track.Reference.Contains("://", StringComparison.Ordinal) =>
                    L("Streaming tracks cannot be prepared without a local audio file."),
                VirtualDJTrackState.Unsupported => L("This file type cannot be prepared."),
                VirtualDJTrackState.Unresolved => L("The track's path cannot be resolved safely."),
                _ => null,
            };
            if (_unavailable is not null)
                _status = new SongPreparationStatus(track.Reference, "error", "error", _unavailable);
            _analysisIndicator = Indicator(_analysis);
            _stemsIndicator = Indicator(_stems);
            _showIndicator = Indicator(_show);
            _timecodeIndicator = Indicator(_timecode);
            var line = new Grid();
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(2, GridUnitType.Star) });
            for (var i = 0; i < 4; i++) line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            Grid.SetColumn(_analysisIndicator, 1);
            Grid.SetColumn(_stemsIndicator, 2);
            Grid.SetColumn(_showIndicator, 3);
            Grid.SetColumn(_timecodeIndicator, 4);
            Grid.SetColumn(Genre.Control, 5);
            Genre.Control.HorizontalAlignment = HorizontalAlignment.Right;
            Genre.Control.IsEnabled = track.State == VirtualDJTrackState.Ready;
            line.Children.Add(UI.VStack(0, _unavailable is null ? UI.Text(_title, Font.Body).Lines(1)
                : UI.Text(_title, Font.Body).Secondary().Lines(1), _progress));
            line.Children.Add(_analysisIndicator);
            line.Children.Add(_stemsIndicator);
            line.Children.Add(_showIndicator);
            line.Children.Add(_timecodeIndicator);
            line.Children.Add(Genre.Control);
            Item = new ListViewItem
            {
                Content = line, Tag = track.State == VirtualDJTrackState.Ready ? track.Path : null,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
            };
            if (_unavailable is not null) Item.Tooltip(_unavailable);
            Update();
        }

        static Border Indicator(FontIcon icon) => new()
        {
            Width = 26, Height = 24, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
            Child = icon, HorizontalAlignment = HorizontalAlignment.Center,
        };

        public void SetStatus(SongPreparationStatus? status) { _status = status; Update(); }
        public void ForgetLightingStatus()
        {
            if (_status is { } status && _unavailable is null)
                _status = status with { Show = null, Timecode = null };
            Update();
        }
        public void ShowGenerated(bool regular, bool timecode)
        {
            _status = (_status ?? new SongPreparationStatus(_file, "cached", "missing", null))
                with { Show = regular ? "saved" : _status?.Show, Timecode = timecode ? "saved" : _status?.Timecode };
            Update();
        }
        public void SetJobs(IReadOnlyDictionary<SongPreparationKind, SongAnalysisItem>? jobs, bool running)
        {
            var audio = jobs?.GetValueOrDefault(SongPreparationKind.Audio)?.State == SongAnalysisState.Complete
                && _jobs?.GetValueOrDefault(SongPreparationKind.Audio)?.State != SongAnalysisState.Complete;
            var stems = jobs?.GetValueOrDefault(SongPreparationKind.Instruments)?.State == SongAnalysisState.Complete
                && _jobs?.GetValueOrDefault(SongPreparationKind.Instruments)?.State != SongAnalysisState.Complete;
            if (audio || stems)
            {
                var status = _status ?? new SongPreparationStatus(_file, "missing", "missing", null);
                _status = status with { Analysis = audio ? "cached" : status.Analysis, Stems = stems ? "cached" : status.Stems };
            }
            _jobs = jobs;
            _running = running;
            Update();
        }
        public void SetProgress(SongAnalysisItem job)
        {
            if (_jobs is null || !_jobs.ContainsKey(job.Kind)) return;
            var updated = new Dictionary<SongPreparationKind, SongAnalysisItem>(_jobs) { [job.Kind] = job };
            _jobs = updated;
            Update();
        }

        void Update()
        {
            static string State(string? value) => value switch
            {
                "cached" => L("Cached"),
                "missing" => L("Not cached"),
                "error" => L("Error"),
                "queued" => L("Queued"),
                "running" => L("Analysing…"),
                "stopped" => L("Stopped"),
                "incomplete" => L("Incomplete cache — prepare again"),
                "stale" => L("Out of date — prepare again"),
                "unreadable" => L("Cannot open the file"),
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
                SongAnalysisState.Cancelled => "stopped",
                _ => cached,
            };
            var analysisState = JobState(analysisJob, _status?.Analysis);
            var stemsState = JobState(stemsJob, _status?.Stems);
            var analysisLabel = L("Audio analysis: {0}", analysisJob?.State == SongAnalysisState.Running
                ? Formatting.SongPreparationStage(analysisJob) : State(analysisState));
            var stemsLabel = L("Instruments: {0}", stemsJob?.State == SongAnalysisState.Running
                ? Formatting.SongPreparationStage(stemsJob) : State(stemsState));
            var current = analysisJob?.State == SongAnalysisState.Running ? analysisJob
                : stemsJob?.State == SongAnalysisState.Running ? stemsJob : null;
            var problem = _unavailable ?? (_status?.Analysis == "unreadable"
                ? L("The file cannot be accessed: {0}", _status.Error ?? "") : null);
            _progress.Text = current is null ? problem ?? "" : Formatting.SongPreparationStage(current);
            _progress.Visibility = _progress.Text.Length == 0 ? Visibility.Collapsed : Visibility.Visible;
            var analysisError = DisplayError(analysisJob?.State == SongAnalysisState.Failed ? analysisJob.Error : _status?.Error);
            var stemsError = DisplayError(stemsJob?.State == SongAnalysisState.Failed ? stemsJob.Error : _status?.Error);
            static void SetIndicator(Border indicator, FontIcon icon, string? state, string label, string? error)
            {
                if (state == "cached") icon.Foreground(Tint.Green);
                else if (state is "error" or "unreadable") icon.Foreground(Tint.Red);
                else if (state is "queued" or "running" or "incomplete" or "stale") icon.Foreground(Tint.Orange);
                else icon.Secondary();
                var tooltip = state is "error" or "unreadable" && error is { Length: > 0 }
                    ? $"{label}: {error}" : label;
                indicator.Tooltip(tooltip);
            }
            SetIndicator(_analysisIndicator, _analysis, analysisState, analysisLabel, analysisError);
            SetIndicator(_stemsIndicator, _stems, stemsState, stemsLabel, stemsError);
            static string Saved(string? value) => value switch
            {
                "saved" => L("Saved"),
                "missing" => L("None"),
                "error" => L("Error"),
                _ => L("Checking…"),
            };
            var showLabel = L("Show: {0}", Saved(_status?.Show));
            var timecodeLabel = L("Timecode show: {0}", Saved(_status?.Timecode));
            SetIndicator(_showIndicator, _show, _status?.Show == "saved" ? "cached" : _status?.Show, showLabel, null);
            SetIndicator(_timecodeIndicator, _timecode, _status?.Timecode == "saved" ? "cached" : _status?.Timecode,
                timecodeLabel, null);
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(Item,
                $"{_title}, {analysisLabel}, {stemsLabel}, {showLabel}, {timecodeLabel}{(_unavailable is null ? "" : $", {_unavailable}")}");
        }
    }

    async Task Refresh()
    {
        if (_favoriteTree.SelectedNode is { Content: Folder favorite } favoriteNode)
        {
            await Task.WhenAll(LoadFolders(favoriteNode), LoadSongs(favorite.Value.Path));
            return;
        }
        if (_tree.SelectedNode is { Content: DJList list } djNode)
        {
            if (list.Value.Kind == VirtualDJListKind.Directory) await LoadDJFolders(djNode);
            else await LoadDJSongs(() => VirtualDJLibrary.Read(list.Value), list.ToString());
            return;
        }
        if (_tree.SelectedNode is { Content: MixxxNode mixxx })
        {
            await LoadDJSongs(() => MixxxSongLibrary.Read(mixxx.Value), mixxx.ToString(), mixxx: true);
            return;
        }
        if (_tree.SelectedNode is { Content: DjayNode djay })
        {
            await LoadDJSongs(djay.Read, djay.ToString(), djay: true);
            return;
        }
        if (_tree.SelectedNode is { Content: DjayRoot { Database: not null } } djayRoot)
        {
            await LoadDjay(djayRoot);
            return;
        }
        if (_tree.SelectedNode is not { Content: Folder folder } node) { await LoadRoots(); return; }
        await Task.WhenAll(LoadFolders(node), LoadSongs(folder.Value.Path));
    }
}
