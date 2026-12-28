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
            UpdateTooltip();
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
        var automatic = snapshot.EstimateState switch
        {
            "detected" when snapshot.Estimate is { } estimate => L("Automatic (estimate: {0})", GenreArt.Title(estimate)),
            "unknown" => L("Automatic (genre unknown)"),
            "missing" => L("Automatic (not analysed)"),
            _ => L("Automatic (estimate unavailable)"),
        };
        Control.ItemsSource = new[] { new Choice(null, automatic) }
            .Concat(snapshot.Genres.Select(name => new Choice(name, GenreArt.Title(name)))).ToArray();
        Control.SelectedIndex = snapshot.Choice is null ? 0 : Array.IndexOf(snapshot.Genres, snapshot.Choice) + 1;
        _updating = false;
        UpdateTooltip();
    }

    void UpdateTooltip()
    {
        if (Snapshot is not { } snapshot) return;
        var text = Dirty ? L("Genre change not saved.")
            : snapshot.Source == "legacy" ? L("This choice comes from an older filename-based override.")
            : Selected is null ? L("Genre is chosen automatically.") : L("Genre chosen manually.");
        if (Selected is null)
            text += " " + (snapshot.EstimateState == "error"
                ? L("Could not read the offline genre estimate: {0}", snapshot.EstimateError ?? "")
                : L("This offline estimate may differ from the live show's genre."));
        Control.Tooltip(text);
    }
}
