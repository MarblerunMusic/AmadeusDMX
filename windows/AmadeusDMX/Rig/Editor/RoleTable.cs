namespace AmadeusDMX;

public sealed class RoleTable(RigEditorModel editor)
{
    readonly ListView _list = new() { SelectionMode = ListViewSelectionMode.Extended };
    readonly TextBlock _message = UI.Text("", Font.Caption).Foreground(Tint.Orange).Wrap();
    bool _quiet;
    string _shape = "";

    public FrameworkElement Build()
    {
        ComboBox? apply = null;
        apply = UI.Picker(["", .. FixtureRoles.All], "", RoleName, role =>
        {
            if (role.Length > 0) Apply(editor.SelectedFixtures, role);
            apply?.Select("");
        });
        var panel = UI.VStack(8,
            UI.Text(L("Roles are saved with this rig but do not change the show yet. Room fixtures still respond to the show and blackout."),
                Font.Callout).Foreground(Tint.Orange).Wrap(),
            UI.Text(L("Unmounting a fixture removes its role when the rig is saved."), Font.Caption).Secondary().Wrap(),
            UI.Row(L("Apply to selected"), apply),
            _message,
            _list.Grow()).Padding(12);
        _list.SelectionChanged += (_, _) =>
        {
            if (_quiet) return;
            editor.Select(_list.SelectedItems.OfType<ListViewItem>().Select(i => i.Tag).OfType<string>().ToList());
        };
        panel.Bind(editor, [nameof(RigEditorModel.Version), nameof(RigEditorModel.SelectedFixtures)], _ => Refresh());
        Refresh();
        return panel;
    }

    void Refresh()
    {
        var fixtures = editor.Doc.Fixtures.Where(f => !f.Waiting).OrderBy(f => f.Universe).ThenBy(f => f.Address)
            .ThenBy(f => f.Id, StringComparer.Ordinal).ToList();
        var shape = string.Join("|", editor.SetName, string.Join(";", fixtures.Select(f =>
            $"{f.Id}\u001f{f.Key}\u001f{f.Mode}\u001f{f.PatchText}\u001f{editor.Doc.LightingRole(f.Id)}")));
        _quiet = true;
        try
        {
            if (shape != _shape)
            {
                _shape = shape;
                _list.Items.Clear();
                foreach (var fixture in fixtures) _list.Items.Add(Row(fixture));
            }
            _list.SelectedItems.Clear();
            foreach (var item in _list.Items.OfType<ListViewItem>())
                if (item.Tag is string id && editor.SelectedFixtures.Contains(id)) _list.SelectedItems.Add(item);
        }
        finally { _quiet = false; }
    }

    ListViewItem Row(PlacedFixture fixture)
    {
        var role = editor.Doc.LightingRole(fixture.Id);
        string[] choices = FixtureRoles.All.Contains(role) ? FixtureRoles.All : [.. FixtureRoles.All, role];
        var picker = UI.Picker(choices, role, RoleName, selected => Apply([fixture.Id], selected));
        picker.Width = 150;
        var def = editor.Definition(fixture.Key);
        var name = def is null ? fixture.Key : def.Name;
        var text = UI.VStack(2, UI.Text(fixture.Id, Font.Callout).Lines(1),
            UI.Text($"{fixture.PatchText} · {name}", Font.Caption).Secondary().Lines(1));
        var compatibility = FixtureRoles.All.Contains(role)
            ? FixtureRoles.Compatibility(role, def, fixture.Mode) : RoleCompatibility.Unknown;
        var hint = compatibility == RoleCompatibility.Incompatible ? L("This fixture cannot perform this role.")
            : compatibility == RoleCompatibility.Unknown ? L("Role compatibility could not be verified.") : "";
        var row = UI.HStack(6, text.Grow(), picker);
        return new ListViewItem
        {
            Tag = fixture.Id,
            Content = UI.VStack(2, row, hint.Length == 0 ? null : UI.Text(hint, Font.Caption).Foreground(Tint.Orange).Wrap()),
            HorizontalContentAlignment = HorizontalAlignment.Stretch,
        };
    }

    void Apply(IEnumerable<string> selected, string role)
    {
        if (!FixtureRoles.All.Contains(role)) return;
        var ids = selected.ToHashSet();
        var fixtures = editor.Doc.Fixtures.Where(f => !f.Waiting && ids.Contains(f.Id)).ToList();
        if (fixtures.Count == 0) { _message.Text = L("Select fixtures first."); return; }
        var assignment = FixtureRoles.Assignment(fixtures.Select(f =>
            (f.Id, FixtureRoles.Compatibility(role, editor.Definition(f.Key), f.Mode))).ToList());
        editor.SetLightingRole(assignment.Apply, role);
        var notes = new List<string>();
        if (assignment.Skipped.Count > 0) notes.Add(L("Skipped incompatible fixtures: {0}", string.Join(", ", assignment.Skipped)));
        else if (assignment.Incompatible.Count > 0) notes.Add(L("This fixture cannot perform this role."));
        if (assignment.Unknown.Count > 0) notes.Add(L("Could not verify compatibility: {0}", string.Join(", ", assignment.Unknown)));
        _message.Text = string.Join("\n", notes);
    }

    static string RoleName(string role) => role switch
    {
        "" => L("Choose a role…"),
        "default" => L("Default"),
        "primary_mover" => L("Primary mover"),
        "secondary_mover" => L("Secondary mover"),
        "tertiary_mover" => L("Tertiary mover"),
        "primary_wash" => L("Primary wash"),
        "secondary_wash" => L("Secondary wash"),
        "tertiary_wash" => L("Tertiary wash"),
        "primary_spot" => L("Primary spotlight"),
        "secondary_spot" => L("Secondary spotlight"),
        "tertiary_spot" => L("Tertiary spotlight"),
        "effect" => L("Effect"),
        "laser" => L("Laser"),
        "strobe" => L("Strobe"),
        "blinder" => L("Blinder"),
        "room" => L("Room"),
        _ => L("Unknown role: {0}", role),
    };
}
