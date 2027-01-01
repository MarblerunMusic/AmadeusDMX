namespace AmadeusDMX;

sealed class SongLightingPanel
{
    sealed record Choice(string Mode, string? Value = null);

    readonly Grid _root = new() { RowSpacing = 8, Padding = new Thickness(12) };
    readonly Grid _fields = new() { ColumnSpacing = 16, RowSpacing = 10 };
    readonly TextBlock _message = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _selection = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly Button _save, _undo, _redo, _recover, _discard, _reload, _fillRules, _fillDirector, _fillSettings,
        _reset, _selectFields, _showSettings, _copy;
    readonly HashSet<string> _fillFields = [];
    readonly TextBlock _missing = UI.Text("", Font.Caption).Foreground(Tint.Red).Wrap();
    readonly List<Action> _updateMissing = [];
    readonly Action _changed;
    SongLightingDraft? _draft;
    int[] _selected = [];
    bool _enabled, _canDiscard, _canRecover, _canGenerate, _rendering;
    int _columns;

    public SongLightingPanel(Action save, Action recover, Action discard, Action reload, Action changed,
        Action<bool, string[]> fill, Action fillSettings, Action showSettings, Action copy)
    {
        _changed = changed;
        _save = UI.Button(L("Save lighting"), save);
        _recover = UI.Button(L("Recover previous lighting…"), recover);
        _copy = UI.Button(L("Copy lighting from another rig…"), copy)
            .Tooltip(L("Choose a source show explicitly and review unsupported choices before copying. Existing destination shows are never replaced; unusable shows are rejected."));
        _discard = UI.Button(L("Discard lighting changes…"), discard);
        _reload = UI.Button(L("Retry loading"), reload);
        _undo = UI.Button(L("Undo lighting"), () => { _draft?.Undo(); Render(); _changed(); });
        _redo = UI.Button(L("Redo lighting"), () => { _draft?.Redo(); Render(); _changed(); });
        _fillRules = UI.Button(L("Fill with rules"), () => fill(true, [.. _fillFields]));
        _fillDirector = UI.Button(L("Fill with director"), () => fill(false, [.. _fillFields]))
            .Tooltip(L("Uses OpenAI and your current choices as guidance. Requires a key and connection; API charges may apply."));
        _fillSettings = UI.Button(L("Fill settings…"), fillSettings);
        _showSettings = UI.Button(L("Saved show settings…"), showSettings);
        _reset = UI.Button(L("Use generated values"), () =>
        {
            _draft?.Apply(_fillFields.Select(field => new SongLightingOperation(_selected, field, true, null)));
            Render();
            _changed();
        });
        _selectFields = UI.Button(L("Select all fields"), () =>
        {
            if (_draft is not { } draft) return;
            if (_fillFields.Count == draft.Data.Fields.Length) _fillFields.Clear();
            else foreach (var field in draft.Data.Fields) _fillFields.Add(field.Name);
            Render();
        });
        _root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        _root.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var title = UI.HStack(8, UI.Text(L("Section lighting"), Font.Headline).Grow(), _undo, _redo, _save);
        var detail = UI.VStack(8, _selection, _message, _missing,
            _selectFields,
            UI.HStack(8, _fillRules, _fillDirector),
            UI.HStack(8, _fillSettings, _reset),
            new Expander
            {
                Header = L("Saved show and recovery"),
                Content = UI.VStack(8, _showSettings, _recover, _discard, _reload, _copy),
                HorizontalAlignment = HorizontalAlignment.Stretch,
            });
        var scroll = new ScrollViewer
        {
            Content = UI.VStack(12, detail, _fields), VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        Grid.SetRow(scroll, 1);
        _root.Children.Add(title);
        _root.Children.Add(scroll);
        _root.SizeChanged += (_, _) =>
        {
            var columns = _root.ActualWidth >= 820 ? 2 : 1;
            if (columns != _columns) Render();
        };
        UpdateButtons();
    }

    public FrameworkElement Build() => new Border
    {
        Child = _root, BorderThickness = new Thickness(1), BorderBrush = ShowUI.Ink(0.18), MinHeight = 120,
    };

    public void Show(SongLightingDraft? draft, int[] selected, string message, bool enabled, bool canRecover, bool canDiscard, bool canReload,
        bool canGenerate)
    {
        _draft = draft;
        _selected = selected;
        _message.Text = message;
        _enabled = enabled;
        _canRecover = canRecover;
        _canGenerate = canGenerate;
        _canDiscard = canDiscard;
        _reload.IsEnabled = canReload;
        Render();
    }

    public void UpdateButtons()
    {
        _save.IsEnabled = _enabled && _draft?.Dirty == true;
        _undo.IsEnabled = _enabled && _draft?.CanUndo == true;
        _redo.IsEnabled = _enabled && _draft?.CanRedo == true;
        _discard.IsEnabled = _canDiscard && _draft?.Dirty == true;
        _recover.IsEnabled = _canRecover && _draft?.Dirty != true;
        _copy.IsEnabled = _canRecover && _draft is null;
        _reset.IsEnabled =
            _enabled && _draft is not null && _selected.Length > 0 && _fillFields.Count > 0;
        _fillRules.IsEnabled = _fillDirector.IsEnabled = _reset.IsEnabled && _canGenerate && _draft?.Data.Settings.Ambience != "on";
        _selectFields.IsEnabled = _enabled;
        _fillSettings.IsEnabled = _enabled && _draft?.Data.Settings.Ambience != "on";
        _showSettings.IsEnabled = _enabled && _draft?.Dirty != true && _canGenerate;
        _selectFields.Content = _draft is not null && _fillFields.Count == _draft.Data.Fields.Length
            ? L("Clear field selection") : L("Select all fields");
        var incomplete = _draft is null ? 0
            : Enumerable.Range(0, _draft.Data.Sections.Length).Count(index => _draft.MissingFields(index).Length > 0);
        _missing.Text = incomplete == 0 ? "" : L("{0} sections have blank lighting choices. Rules fill them temporarily during playback; Save keeps the blanks.", incomplete);
        foreach (var update in _updateMissing) update();
    }

    public static string FieldName(string name) => name.Split("__", StringSplitOptions.None)[^1] switch
    {
        "enabled" => L("Role lighting"),
        "laser_look" => L("Laser look"),
        "laser_move" => L("Laser movement"),
        "laser_color" => L("Laser colour"),
        "screen" => L("LED Wall"),
        "special" => L("Special"),
        "palette" => L("Palette"),
        "intensity" => L("Intensity"),
        "dynamics" => L("Dynamics"),
        "par_base" => L("Between hits"),
        "par_accent" => L("On a hit"),
        "trigger" => L("A hit is"),
        "head_light" => L("Light"),
        "head_trigger" => L("Pulses on"),
        "movement" => L("Path"),
        "move_clock" => L("Clock"),
        "formation" => L("Formation"),
        "aim" => L("Aim"),
        "head_color" => L("Colour"),
        "beam_fx" => L("Beam"),
        "gobo_style" => L("Gobo"),
        "zoom" => L("Zoom"),
        "grouping" => L("Together"),
        "featured" => L("Featured"),
        "movement2" => L("Others path"),
        "formation2" => L("Others formation"),
        "layer_split" => L("Layering"),
        "base_glow" => L("Base glow"),
        "wall_cells" => L("Wall cells"),
        "fog" => L("Smoke"),
        _ => name.Replace('_', ' '),
    };

    internal static string Display(string field, string value) => value == "inherit" ? L("Inherit shared lighting")
        : field.EndsWith("__enabled", StringComparison.Ordinal) ? value == "true" ? L("On") : L("Off")
        : field == "zoom" && value.StartsWith("level_", StringComparison.Ordinal)
        ? L("Zoom: {0}%", value["level_".Length..])
        : field == "zoom" && value.StartsWith("sweep_", StringComparison.Ordinal)
        ? L("Sweep: {0} seconds per cycle", value["sweep_".Length..])
        : field == "featured"
        ? value.Length == 0 ? L("None") : value
        : Formatting.Capitalized(L(value).Replace('_', ' '));

    FrameworkElement Field(SongLightingDraft draft, SongLightingField field, string heading)
    {
        var values = _selected.Select(index => draft.Get(index, field.Name)).Distinct().ToArray();
        var current = values.Length == 1
            ? values[0].Manual ? new Choice("manual", values[0].Value) : new Choice("inherit")
            : new Choice("mixed");
        var picker = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch, IsEnabled = _enabled };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(picker, L("{0}: {1}", L(heading), FieldName(field.Name)));
        if (current.Mode == "mixed")
            picker.Items.Add(new ComboBoxItem { Content = L("Mixed — leave unchanged"), Tag = current, IsEnabled = false });
        picker.Items.Add(new ComboBoxItem { Content = L("Use generated value"), Tag = new Choice("inherit") });
        picker.Items.Add(new ComboBoxItem { Content = L("Blank — fill with rules"), Tag = new Choice("manual") });
        foreach (var value in field.Choices)
            picker.Items.Add(new ComboBoxItem
            {
                Content = field.Unavailable.Contains(value) ? L("{0} — unavailable on this rig", Display(field.Name, value))
                    : Display(field.Name, value),
                Tag = new Choice("manual", value), IsEnabled = !field.Unavailable.Contains(value),
            });
        picker.SelectedIndex = picker.Items.Cast<ComboBoxItem>().ToList().FindIndex(item => Equals(item.Tag, current));
        picker.SelectionChanged += (_, _) =>
        {
            if (picker.SelectedItem is not ComboBoxItem { Tag: Choice choice } || choice.Mode == "mixed") return;
            draft.Set(_selected, field.Name, new SongLightingValue(choice.Mode == "manual", choice.Value));
            UpdateButtons();
            _changed();
        };
        var generated = _selected.SelectMany(index => draft.Data.Sections[index][field.Name].Generated)
            .Distinct().Select(value => Display(field.Name, value)).ToArray();
        var generatedText = string.Join(", ", generated.Take(4)) + (generated.Length > 4 ? "…" : "");
        var selected = new CheckBox { Content = FieldName(field.Name), IsChecked = _fillFields.Contains(field.Name),
            IsEnabled = _enabled };
        selected.Checked += (_, _) => { _fillFields.Add(field.Name); UpdateButtons(); };
        selected.Unchecked += (_, _) => { _fillFields.Remove(field.Name); UpdateButtons(); };
        var missingText = UI.Text(L("Blank — required lighting choice"), Font.Caption).Foreground(Tint.Red).Wrap();
        void UpdateMissing() => missingText.Visible(_selected.Any(index => draft.MissingFields(index).Contains(field.Name)));
        _updateMissing.Add(UpdateMissing);
        UpdateMissing();
        return UI.VStack(3, selected, picker,
            missingText,
            UI.Text(L("Generated: {0}", generatedText), Font.Caption).Secondary().Wrap());
    }

    void Render()
    {
        if (_rendering) return;
        _rendering = true;
        try
        {
            _fields.Children.Clear();
            _updateMissing.Clear();
            _fields.RowDefinitions.Clear();
            _fields.ColumnDefinitions.Clear();
            _columns = _root.ActualWidth >= 820 ? 2 : 1;
            for (var i = 0; i < _columns; i++)
                _fields.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            _selection.Text = _draft is null || _selected.Length == 0 ? L("Select one or more song sections.")
                : L("Editing {0} selected sections on {1}.", _selected.Length, _draft.Data.RigLabel);
            if (_draft is { } current)
                _fillFields.IntersectWith(current.Data.Fields.Select(field => field.Name));
            if (_draft is { } draft && _selected.Length > 0)
            {
                var rowIndex = 0;
                foreach (var group in SongLightingLayout.Arrange(draft.Data.Fields))
                {
                    _fields.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                    var heading = UI.Text(L(group.Title), Font.Headline);
                    if (group.Fields.Any(field => field.Name.Contains("__")))
                        heading.Tooltip(L("Role looks share the song's sections and physical groups. Inherit shared lighting links a field to the shared look; Use generated value restores the director's choice. Spotlights keep their rig targets and brightness limits."));
                    Grid.SetRow(heading, rowIndex++);
                    Grid.SetColumnSpan(heading, _columns);
                    _fields.Children.Add(heading);
                    if (group.Title == "Moving heads" && !group.Fields.Any(field => field.Name == "zoom"))
                    {
                        _fields.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                        var note = UI.Text(draft.Data.Settings.Ambience == "on"
                            ? L("Zoom is managed by Ambience in this show.")
                            : L("Zoom controls require a moving head with a mapped Zoom channel in this rig."),
                            Font.Caption).Secondary().Wrap();
                        Grid.SetRow(note, rowIndex++);
                        Grid.SetColumnSpan(note, _columns);
                        _fields.Children.Add(note);
                    }
                    for (var i = 0; i < group.Fields.Length; i++)
                    {
                        if (i % _columns == 0) _fields.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                        var row = Field(draft, group.Fields[i], group.Title);
                        Grid.SetColumn(row, i % _columns);
                        Grid.SetRow(row, rowIndex + i / _columns);
                        _fields.Children.Add(row);
                    }
                    rowIndex += (group.Fields.Length + _columns - 1) / _columns;
                }
            }
            UpdateButtons();
        }
        finally { _rendering = false; }
    }
}
