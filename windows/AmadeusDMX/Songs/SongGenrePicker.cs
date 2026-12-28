namespace AmadeusDMX;

sealed class SongGenrePicker
{
    sealed record Choice(string? Value, string Label)
    {
        public override string ToString() => Label;
    }

    bool _updating;
    public ComboBox Control { get; } = new() { MinWidth = 135 };
    public SongGenreSnapshot? Snapshot { get; private set; }
    public int Revision { get; private set; }
    public string? Selected => (Control.SelectedItem as Choice)?.Value;
    public bool Dirty => Snapshot is { } snapshot && Selected != snapshot.Choice;
    public event Action? Changed;

    public SongGenrePicker()
    {
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(Control, L("Song genre"));
        Control.SelectionChanged += (_, _) =>
        {
            if (_updating || Snapshot is null) return;
            Control.Tooltip(Dirty ? L("Genre change not saved.") : L("Genre selection."));
            Changed?.Invoke();
        };
        Placeholder(L("Genre…"));
    }

    public void Placeholder(string text)
    {
        _updating = true;
        Revision++;
        Snapshot = null;
        Control.ItemsSource = new[] { new Choice(null, text) };
        Control.SelectedIndex = 0;
        _updating = false;
    }

    public void SetSnapshot(SongGenreSnapshot snapshot)
    {
        _updating = true;
        Revision++;
        Snapshot = snapshot;
        Control.ItemsSource = new[] { new Choice(null, L("Automatic")) }
            .Concat(snapshot.Genres.Select(name => new Choice(name, GenreArt.Title(name)))).ToArray();
        Control.SelectedIndex = snapshot.Choice is null ? 0 : Array.IndexOf(snapshot.Genres, snapshot.Choice) + 1;
        Control.Tooltip(snapshot.Source == "legacy" ? L("This choice comes from an older filename-based override.")
            : snapshot.Choice is null ? L("Genre is chosen automatically.") : L("Genre chosen manually."));
        _updating = false;
    }
}
