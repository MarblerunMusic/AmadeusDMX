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

    sealed record Song(string Path)
    {
        public override string ToString() => System.IO.Path.GetFileName(Path);
    }

    readonly TreeView _tree = new() { SelectionMode = TreeViewSelectionMode.Single };
    readonly ListView _songs = new() { SelectionMode = ListViewSelectionMode.Extended };
    readonly TextBlock _treeStatus = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _path = UI.Text("", Font.Headline).Lines(1);
    readonly TextBlock _status = UI.Text(L("Select a folder to see its songs."), Font.Callout).Secondary().Wrap();
    int _rootsVersion, _selectionVersion;
    bool _started;

    public FrameworkElement Build()
    {
        _tree.Expanding += (sender, e) =>
        {
            if (e.Node.Content is Folder { Loaded: false }) _ = LoadFolders(e.Node);
        };
        _tree.SelectionChanged += (_, _) =>
        {
            if (_tree.SelectedNode?.Content is Folder folder) _ = LoadSongs(folder.Value.Path);
            else
            {
                ++_selectionVersion;
                _path.Text = "";
                _songs.ItemsSource = null;
                _status.Text = L("Select a folder to see its songs.");
            }
        };
        var refresh = UI.IconButton("arrow.triangle.2.circlepath", L("Refresh folders and songs"), () => _ = Refresh());
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(refresh, L("Refresh folders and songs"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_tree, L("Folders"));
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(_songs, L("Songs"));
        var left = new Grid { Padding = new Thickness(12, 12, 8, 12) };
        left.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        left.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        left.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var header = UI.HStack(8, UI.Text(L("Folders"), Font.Headline).Grow(), refresh);
        Grid.SetRow(_treeStatus, 1);
        Grid.SetRow(_tree, 2);
        left.Children.Add(header);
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
        root.Loaded += (_, _) => { if (!_started) { _started = true; _ = LoadRoots(); } };
        return root;
    }

    static TreeViewNode Node(SongFolder folder)
    {
        var node = new TreeViewNode { Content = new Folder(folder) };
        node.Children.Add(new TreeViewNode { Content = L("Loading folders…") });
        return node;
    }

    async Task LoadRoots()
    {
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
        var version = ++_selectionVersion;
        _path.Text = path;
        _songs.ItemsSource = null;
        _status.Text = L("Loading songs…");
        try
        {
            var files = await Task.Run(() => SongBrowser.Songs(path));
            if (version != _selectionVersion) return;
            _songs.ItemsSource = files.Select(f => new Song(f)).ToList();
            _status.Text = files.Count == 0 ? L("No supported audio files in this folder.")
                : files.Count == 1 ? L("1 song") : L("{0} songs", files.Count);
        }
        catch (Exception e) when (e is IOException or UnauthorizedAccessException or System.Security.SecurityException)
        {
            if (version == _selectionVersion) _status.Text = L("Could not read this folder: {0}", e.Message);
        }
    }

    async Task Refresh()
    {
        if (_tree.SelectedNode is not { Content: Folder folder } node) { await LoadRoots(); return; }
        await Task.WhenAll(LoadFolders(node), LoadSongs(folder.Value.Path));
    }
}
