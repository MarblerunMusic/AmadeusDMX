namespace AmadeusDMX;

sealed class SongLightingPanel
{
    sealed record Choice(string Mode, string? Value = null);

    readonly Grid _root = new() { RowSpacing = 8, Padding = new Thickness(12) };
    readonly Grid _fields = new() { ColumnSpacing = 16, RowSpacing = 10 };
    readonly TextBlock _message = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly TextBlock _selection = UI.Text("", Font.Caption).Secondary().Wrap();
    readonly Button _save, _undo, _redo, _recover, _discard, _reload;
    readonly Action _changed;
    SongLightingDraft? _draft;
    int[] _selected = [];
    bool _enabled, _canDiscard, _canRecover, _rendering;
    int _columns;

    public SongLightingPanel(Action save, Action recover, Action discard, Action reload, Action changed)
    {
        _changed = changed;
        _save = UI.Button(L("Save lighting"), save);
        _recover = UI.Button(L("Recover previous lighting…"), recover);
        _discard = UI.Button(L("Discard lighting changes…"), discard);
        _reload = UI.Button(L("Retry loading"), reload);
        _undo = UI.Button(L("Undo lighting"), () => { _draft?.Undo(); Render(); _changed(); });
        _redo = UI.Button(L("Redo lighting"), () => { _draft?.Redo(); Render(); _changed(); });
        _root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        _root.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
        _root.RowDefinitions.Add(new RowDefinition { Height = new GridLength(1, GridUnitType.Star) });
        var title = UI.HStack(8, UI.Text(L("Section lighting"), Font.Headline).Grow(), _undo, _redo, _save);
        var detail = UI.VStack(3, _selection, _message, UI.HStack(8, _recover, _discard, _reload));
        var scroll = new ScrollViewer
        {
            Content = _fields, VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            HorizontalScrollBarVisibility = ScrollBarVisibility.Disabled,
        };
        Grid.SetRow(detail, 1);
        Grid.SetRow(scroll, 2);
        _root.Children.Add(title);
        _root.Children.Add(detail);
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

    public void Show(SongLightingDraft? draft, int[] selected, string message, bool enabled, bool canRecover, bool canDiscard, bool canReload)
    {
        _draft = draft;
        _selected = selected;
        _message.Text = message;
        _enabled = enabled;
        _canRecover = canRecover;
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
    }

    static string FieldName(string name) => name switch
    {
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

    static string Display(string field, string value) => field == "featured"
        ? value.Length == 0 ? L("None") : value
        : Formatting.Capitalized(L(value).Replace('_', ' '));

    FrameworkElement Field(SongLightingDraft draft, SongLightingField field)
    {
        var values = _selected.Select(index => draft.Get(index, field.Name)).Distinct().ToArray();
        var current = values.Length == 1
            ? values[0].Manual ? new Choice("manual", values[0].Value) : new Choice("inherit")
            : new Choice("mixed");
        var picker = new ComboBox { HorizontalAlignment = HorizontalAlignment.Stretch, IsEnabled = _enabled };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(picker, FieldName(field.Name));
        if (current.Mode == "mixed")
            picker.Items.Add(new ComboBoxItem { Content = L("Mixed — leave unchanged"), Tag = current, IsEnabled = false });
        picker.Items.Add(new ComboBoxItem { Content = L("Use generated value"), Tag = new Choice("inherit") });
        picker.Items.Add(new ComboBoxItem { Content = L("Blank — fill with rules"), Tag = new Choice("manual") });
        foreach (var value in field.Choices)
            picker.Items.Add(new ComboBoxItem { Content = Display(field.Name, value), Tag = new Choice("manual", value) });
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
        return UI.VStack(3, UI.Text(FieldName(field.Name), Font.Callout), picker,
            UI.Text(L("Generated: {0}", generatedText), Font.Caption).Secondary().Wrap());
    }

    void Render()
    {
        if (_rendering) return;
        _rendering = true;
        try
        {
            _fields.Children.Clear();
            _fields.RowDefinitions.Clear();
            _fields.ColumnDefinitions.Clear();
            _columns = _root.ActualWidth >= 820 ? 2 : 1;
            for (var i = 0; i < _columns; i++)
                _fields.ColumnDefinitions.Add(new ColumnDefinition { Width = new GridLength(1, GridUnitType.Star) });
            _selection.Text = _draft is null || _selected.Length == 0 ? L("Select one or more song sections.")
                : L("Editing {0} selected sections on {1}.", _selected.Length, _draft.Data.RigLabel);
            if (_draft is { } draft && _selected.Length > 0)
            {
                var rowIndex = 0;
                foreach (var group in SongLightingLayout.Arrange(draft.Data.Fields))
                {
                    _fields.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                    var heading = UI.Text(L(group.Title), Font.Headline);
                    Grid.SetRow(heading, rowIndex++);
                    Grid.SetColumnSpan(heading, _columns);
                    _fields.Children.Add(heading);
                    for (var i = 0; i < group.Fields.Length; i++)
                    {
                        if (i % _columns == 0) _fields.RowDefinitions.Add(new RowDefinition { Height = GridLength.Auto });
                        var row = Field(draft, group.Fields[i]);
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
