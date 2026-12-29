namespace AmadeusDMX;

sealed class SongGenrePicker
{
    sealed record Choice(string? Value, string Label)
    {
        public override string ToString() => Label;
    }

    bool _updating;
    SongGenreSnapshot? _pending;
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
        Control.DropDownClosed += (_, _) => ApplyPending();
        Control.IsEnabledChanged += (_, _) => ApplyPending();
        Placeholder(L("Genre…"));
    }

    public void Placeholder(string text)
    {
        _updating = true;
        Revision++;
        _pending = null;
        Snapshot = null;
        Control.ItemsSource = new[] { new Choice(null, text) };
        Control.SelectedIndex = 0;
        _updating = false;
    }

    public void SetSnapshot(SongGenreSnapshot snapshot)
    {
        _updating = true;
        Revision++;
        _pending = null;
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

    public void OfferSnapshot(SongGenreSnapshot snapshot, int revision)
    {
        if (Revision != revision) return;
        if (Control.IsDropDownOpen || !Control.IsEnabled || Dirty)
        {
            _pending = snapshot;
            return;
        }
        SetSnapshot(snapshot);
    }

    public void OfferChoice(SongGenreSnapshot saved)
    {
        var current = _pending ?? Snapshot;
        if (current?.Identity == saved.Identity)
            OfferSnapshot(current with { Choice = saved.Choice, Source = saved.Source }, Revision);
    }

    void ApplyPending()
    {
        if (_pending is not { } snapshot || Control.IsDropDownOpen || !Control.IsEnabled || Dirty) return;
        SetSnapshot(snapshot);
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
