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
    int _rootsVersion, _selectionVersion;
    bool _started;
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
        right.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        Grid.SetRow(_status, 1);
        Grid.SetRow(_songs, 2);
        right.Children.Add(_path);
        right.Children.Add(_status);
        right.Children.Add(_songs);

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
        root.Loaded += (_, _) => { if (!_started) { _started = true; LoadFavorites(); _ = LoadRoots(); } };
        root.Unloaded += (_, _) => _statusCancellation?.Cancel();
        return root;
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
        var menu = UI.Menu(action);
        if (e.TryGetPosition(item, out var point)) menu.ShowAt(item, point);
        else menu.ShowAt(item);
        e.Handled = true;
    }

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
        _statusCancellation?.Dispose();
        _statusCancellation = new CancellationTokenSource();
        var cancellation = _statusCancellation.Token;
        var version = ++_selectionVersion;
        _path.Text = path;
        _songs.ItemsSource = null;
        _status.Text = L("Loading songs…");
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (version != _selectionVersion) return;
            _songs.ItemsSource = files.Select(f => SongRow(f, null)).ToList();
            _status.Text = files.Count == 0 ? L("No supported audio files in this folder.")
                : files.Count == 1 ? L("1 song") : L("{0} songs", files.Count);
            if (files.Count > 0) await LoadStatuses(files, version, cancellation);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version == _selectionVersion) _status.Text = L("Could not read this folder: {0}", e.Message);
        }

        async Task LoadStatuses(IReadOnlyList<string> files, int version, CancellationToken cancellation)
        {
            if (_model.Workspace is not { } workspace)
            {
                _status.Text = L("Choose an engine workspace to check song cache status.");
                ShowStatuses(files.Select(f => new SongPreparationStatus(f, "error", "error", null)));
                return;
            }
            try
            {
                var statuses = await SongPreparationStatuses.Read(workspace, workspace.Environment, files, cancellation);
                if (version != _selectionVersion || cancellation.IsCancellationRequested) return;
                ShowStatuses(statuses);
            }
            catch (OperationCanceledException) when (cancellation.IsCancellationRequested) { }
            catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.ComponentModel.Win32Exception or InvalidOperationException or JsonException)
            {
                if (version == _selectionVersion && !cancellation.IsCancellationRequested)
                {
                    _status.Text = L("Could not check song cache status: {0}", e.Message);
                    ShowStatuses(files.Select(f => new SongPreparationStatus(f, "error", "error", e.Message)));
                }
            }
        }

        void ShowStatuses(IEnumerable<SongPreparationStatus> statuses)
        {
            var selected = _songs.SelectedItems.OfType<ListViewItem>().Select(i => i.Tag as string).ToHashSet();
            var rows = statuses.Select(s => SongRow(s.Path, s)).ToList();
            _songs.ItemsSource = rows;
            foreach (var row in rows.Where(row => selected.Contains(row.Tag as string))) _songs.SelectedItems.Add(row);
        }

        static ListViewItem SongRow(string path, SongPreparationStatus? status)
        {
            string State(string value) => value switch
            {
                "cached" => L("Cached"),
                "missing" => L("Not cached"),
                _ => L("Error"),
            };
            var analysis = status is null ? L("Checking…") : State(status.Analysis);
            var stems = status is null ? L("Checking…") : State(status.Stems);
            var analysisLabel = L("Audio analysis: {0}", analysis);
            var stemsLabel = L("Instruments: {0}", stems);
            Border StatusIcon(string symbol, string? state, string label)
            {
                var icon = UI.Icon(symbol, 12);
                if (state == "cached") icon.Foreground(Tint.Green);
                else if (state == "error") icon.Foreground(Tint.Red);
                else icon.Secondary();
                var tooltip = state == "error" && status?.Error is { Length: > 0 } error
                    ? $"{label}: {error}" : label;
                return new Border
                {
                    Width = 26, Height = 24, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent),
                    Child = icon, HorizontalAlignment = HorizontalAlignment.Center,
                }.Tooltip(tooltip);
            }
            var line = new Grid();
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(2, GridUnitType.Star) });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = GridLength.Auto });
            line.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            var title = UI.Text(System.IO.Path.GetFileName(path), Font.Body).Lines(1);
            var analysisIcon = StatusIcon("waveform", status?.Analysis, analysisLabel);
            var stemsIcon = StatusIcon(Decks.Step.InstrumentsIcon, status?.Stems, stemsLabel);
            Grid.SetColumn(analysisIcon, 1);
            Grid.SetColumn(stemsIcon, 2);
            line.Children.Add(title);
            line.Children.Add(analysisIcon);
            line.Children.Add(stemsIcon);
            var row = new ListViewItem { Content = line, Tag = path, HorizontalContentAlignment = HorizontalAlignment.Stretch };
            Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(row,
                $"{System.IO.Path.GetFileName(path)}, {analysisLabel}, {stemsLabel}");
            if (status?.Error is { Length: > 0 } error) row.Tooltip(error);
            return row;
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
