namespace AmadeusDMX;

public sealed class RoleTable(AppModel model, RigEditorModel editor)
{
    readonly ListView _list = new() { SelectionMode = ListViewSelectionMode.Extended };
    readonly TextBlock _message = UI.Text("", Font.Caption).Foreground(Tint.Orange).Wrap();
    bool _quiet;
    string _shape = "";
    readonly MoverSelection _mover = new();
    readonly SpotlightSelection _spotlight = new();

    sealed class MoverSelection : Observable
    {
        public string Role { get; private set; } = "secondary_mover";
        public void Select(string role) { Role = role; Changed(nameof(Role)); }
    }

    sealed class SpotlightSelection : Observable
    {
        public string Role { get; private set; } = "primary_spot";
        public void Select(string role) { Role = role; Changed(nameof(Role)); }
    }

    public FrameworkElement Build()
    {
        ComboBox? apply = null;
        apply = UI.Picker(["", .. FixtureRoles.All], "", RoleName, role =>
        {
            if (role.Length > 0) Apply(editor.SelectedFixtures, role);
            apply?.Select("");
        });
        var panel = UI.VStack(8,
            UI.Text(L("Mover, wash and spotlight roles shape shows. Default, Effect, Laser, Strobe and Blinder organize fixtures without changing their behavior. Room lights are controlled manually."),
                Font.Callout).Wrap(),
            UI.Text(L("Unmounting a fixture removes its role when the rig is saved."), Font.Caption).Secondary().Wrap(),
            UI.Row(L("Apply to selected"), apply),
            MoverControls(),
            SpotlightControls(),
            RoomControls(),
            new RoomPanel(model).Build(),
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

    FrameworkElement RoomControls()
    {
        var shared = EditorUI.Keyed(editor, () => $"{editor.RigName}\u001f{editor.Doc.TryRoomLook(out _)}", RoomRoleFields);
        var individual = EditorUI.Keyed(editor, () =>
        {
            var id = editor.SelectedFixtures.Count == 1 ? editor.SelectedFixtures.First() : "";
            RoomOverrides value = new();
            var valid = id.Length > 0 && editor.Doc.TryRoomOverrides(id, out value);
            return $"{editor.RigName}\u001f{id}\u001f{editor.Doc.LightingRole(id)}\u001f{valid}\u001f"
                + (valid ? $"{value.Color is not null}\u001f{value.Brightness is not null}" : "");
        }, RoomFixtureFields);
        var scroll = UI.Scroll(UI.VStack(8,
            UI.Text(L("These saved settings take effect when the night starts. Live Room controls affect the active show."))
                .Secondary().Wrap(),
            shared, individual));
        scroll.MaxHeight = 400;
        return new Expander { Header = L("Room settings"), Content = scroll };
    }

    UIElement RoomRoleFields()
    {
        if (!editor.Doc.TryRoomLook(out _))
            return UI.VStack(8, UI.Text(L("These saved Room settings are invalid. Reset them before editing."))
                .Foreground(Tint.Orange).Wrap(), UI.Button(L("Reset Room Settings"), editor.ResetRoomLook));
        RoomLook Current() => editor.Doc.TryRoomLook(out var look) ? look
            : throw new InvalidOperationException("The saved Room settings became invalid.");
        return UI.VStack(8, UI.Text(L("Shared role look"), Font.Subheadline).Bold(),
            EditorUI.ValueSlider(editor, L("Brightness"), () => Current().Brightness * 100,
                v => editor.SetRoomLook(Current() with { Brightness = v / 100 }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Red"), () => Current().Color.X * 100,
                v => editor.SetRoomLook(Current() with { Color = Current().Color with { X = v / 100 } }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Green"), () => Current().Color.Y * 100,
                v => editor.SetRoomLook(Current() with { Color = Current().Color with { Y = v / 100 } }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Blue"), () => Current().Color.Z * 100,
                v => editor.SetRoomLook(Current() with { Color = Current().Color with { Z = v / 100 } }), 0, 100, 1, "%"));
    }

    UIElement RoomFixtureFields()
    {
        if (editor.SelectedFixtures.Count != 1)
            return UI.Text(L("Select one placed Room fixture to edit its individual settings.")).Secondary().Wrap();
        var id = editor.SelectedFixtures.First();
        if (!editor.Doc.Fixtures.Any(f => f.Id == id && !f.Waiting) || editor.Doc.LightingRole(id) != "room")
            return UI.Text(L("Select one placed Room fixture to edit its individual settings.")).Secondary().Wrap();
        if (!editor.Doc.TryRoomOverrides(id, out _))
            return UI.VStack(8, UI.Text(L("These saved Room fixture settings are invalid. Reset them before editing."))
                .Foreground(Tint.Orange).Wrap(),
                UI.Button(L("Reset Room Fixture Settings"), () => editor.ResetRoomOverrides(id)));
        if (!editor.Doc.TryRoomLook(out _))
            return UI.Text(L("Reset the shared Room settings before editing this fixture.")).Foreground(Tint.Orange).Wrap();
        RoomOverrides Current() => editor.Doc.TryRoomOverrides(id, out var value) ? value
            : throw new InvalidOperationException("The saved Room fixture settings became invalid.");
        RoomLook Shared() => editor.Doc.TryRoomLook(out var value) ? value
            : throw new InvalidOperationException("The saved Room settings became invalid.");
        Vec3 Color() => Current().Color ?? Shared().Color;
        return UI.VStack(8, UI.Text(L("Individual settings: {0}", id), Font.Subheadline).Bold(),
            EditorUI.Toggle(editor, L("Use individual brightness"), () => Current().Brightness is not null,
                v => editor.SetRoomOverrides(id, Current() with { Brightness = v ? Shared().Brightness : null })),
            Current().Brightness is null ? null : EditorUI.ValueSlider(editor, L("Brightness"),
                () => (Current().Brightness ?? Shared().Brightness) * 100,
                v => editor.SetRoomOverrides(id, Current() with { Brightness = v / 100 }), 0, 100, 1, "%"),
            EditorUI.Toggle(editor, L("Use individual colour"), () => Current().Color is not null,
                v => editor.SetRoomOverrides(id, Current() with { Color = v ? Shared().Color : null })),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Red"), () => Color().X * 100,
                v => editor.SetRoomOverrides(id, Current() with { Color = Color() with { X = v / 100 } }), 0, 100, 1, "%"),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Green"), () => Color().Y * 100,
                v => editor.SetRoomOverrides(id, Current() with { Color = Color() with { Y = v / 100 } }), 0, 100, 1, "%"),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Blue"), () => Color().Z * 100,
                v => editor.SetRoomOverrides(id, Current() with { Color = Color() with { Z = v / 100 } }), 0, 100, 1, "%"));
    }

    FrameworkElement SpotlightControls()
    {
        var picker = UI.Picker(FixtureRoles.Spotlights, _spotlight.Role, RoleName, _spotlight.Select);
        var shared = EditorUI.Keyed([editor, _spotlight],
            () => $"{editor.RigName}\u001f{_spotlight.Role}\u001f{editor.Doc.TrySpotlightLook(_spotlight.Role, out _)}",
            SpotlightRoleFields);
        var individual = EditorUI.Keyed(editor, () =>
        {
            var id = editor.SelectedFixtures.Count == 1 ? editor.SelectedFixtures.First() : "";
            var fixture = editor.Doc.Fixtures.FirstOrDefault(f => f.Id == id);
            SpotlightOverrides value = new();
            var valid = id.Length > 0 && editor.Doc.TrySpotlightOverrides(id, out value);
            return $"{editor.RigName}\u001f{id}\u001f{fixture?.Key}\u001f{fixture?.Mode}\u001f{fixture?.Waiting}\u001f"
                + $"{editor.Doc.LightingRole(id)}\u001f{valid}\u001f"
                + (valid ? $"{value.Color is not null}\u001f{value.Brightness is not null}" : "");
        }, SpotlightFixtureFields);
        var content = UI.VStack(8, UI.Row(L("Spotlight role"), picker), shared, individual);
        var scroll = UI.Scroll(content);
        scroll.MaxHeight = 400;
        return new Expander { Header = L("Spotlight settings"), Content = scroll };
    }

    UIElement SpotlightRoleFields()
    {
        var role = _spotlight.Role;
        if (!editor.Doc.TrySpotlightLook(role, out _))
        {
            var canReset = editor.Doc.Raw.GetValueOrDefault("spotlight_roles")?.Object is not null;
            return UI.VStack(8,
                UI.Text(L("These saved spotlight settings are invalid. Reset this role or repair the rig file before editing."))
                    .Foreground(Tint.Orange).Wrap(),
                canReset ? UI.Button(L("Reset Spotlight Role Look"), () => editor.ResetSpotlightLook(role)) : null);
        }
        SpotlightLook Current()
        {
            if (!editor.Doc.TrySpotlightLook(role, out var look))
                throw new InvalidOperationException("The saved spotlight settings became invalid.");
            return look;
        }
        return UI.VStack(8,
            UI.Text(L("Shared role look"), Font.Subheadline).Bold(),
            EditorUI.ValueSlider(editor, L("Brightness"), () => Current().Brightness * 100,
                v => editor.SetSpotlightLook(role, Current() with { Brightness = v / 100 }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Red"), () => Current().Color.X * 100,
                v => editor.SetSpotlightLook(role, Current() with { Color = Current().Color with { X = v / 100 } }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Green"), () => Current().Color.Y * 100,
                v => editor.SetSpotlightLook(role, Current() with { Color = Current().Color with { Y = v / 100 } }), 0, 100, 1, "%"),
            EditorUI.ValueSlider(editor, L("Blue"), () => Current().Color.Z * 100,
                v => editor.SetSpotlightLook(role, Current() with { Color = Current().Color with { Z = v / 100 } }), 0, 100, 1, "%"),
            UI.Text(L("Secondary spotlights can mix in show colours. Tertiary spotlights are subtler and can use a wider beam."))
                .Secondary().Wrap(),
            UI.Text(L("Settings apply to this role across the rig. Changes take effect when the show is loaded."))
                .Secondary().Wrap());
    }

    UIElement SpotlightFixtureFields()
    {
        if (editor.SelectedFixtures.Count != 1)
            return UI.Text(L("Select one placed spotlight to edit its individual settings.")).Secondary().Wrap();
        var id = editor.SelectedFixtures.First();
        var fixture = editor.Doc.Fixtures.FirstOrDefault(f => f.Id == id && !f.Waiting);
        var role = editor.Doc.LightingRole(id);
        if (fixture is null || !FixtureRoles.Spotlights.Contains(role))
            return UI.Text(L("Select one placed spotlight to edit its individual settings.")).Secondary().Wrap();
        if (!editor.Doc.TrySpotlightOverrides(id, out _))
            return UI.VStack(8,
                UI.Text(L("These saved fixture spotlight settings are invalid; reset them before editing."))
                    .Foreground(Tint.Orange).Wrap(),
                UI.Button(L("Reset Spotlight Settings"), () => editor.ResetSpotlightOverrides(id)));
        if (!editor.Doc.TrySpotlightLook(role, out _))
            return UI.Text(L("Repair the shared spotlight role settings before editing this fixture.")).Foreground(Tint.Orange).Wrap();
        SpotlightOverrides Current()
        {
            if (!editor.Doc.TrySpotlightOverrides(id, out var value))
                throw new InvalidOperationException("The saved fixture spotlight settings became invalid.");
            return value;
        }
        SpotlightLook Shared()
        {
            if (!editor.Doc.TrySpotlightLook(role, out var value))
                throw new InvalidOperationException("The saved spotlight role settings became invalid.");
            return value;
        }
        Vec3 Color() => Current().Color ?? Shared().Color;
        Vec3 Target() => Current().Target ?? new Vec3(editor.Doc.Width / 2, -1.3, 1);
        var def = editor.Definition(fixture.Key);
        var moving = def?.IsMoving == true || def?.Parts.GetValueOrDefault(fixture.Mode)?.Any(p => p.Kind == "moving_head") == true;
        return UI.VStack(8,
            UI.Text(L("Individual settings: {0}", id), Font.Subheadline).Bold(),
            UI.Text(L("Lights the DJ takes priority. Fixed lights use their rig position and aim. Moving targets are subject to safety limits."))
                .Secondary().Wrap(),
            !moving ? null : UI.Text(L("X is measured from the left of the stage, Y from its front edge toward the audience, and Z from the floor. A target at the fixture's position keeps it dark."))
                .Secondary().Wrap(),
            EditorUI.Toggle(editor, L("Use individual brightness"), () => Current().Brightness is not null,
                v => editor.SetSpotlightOverrides(id, Current() with { Brightness = v ? Shared().Brightness : null })),
            Current().Brightness is null ? null : EditorUI.ValueSlider(editor, L("Brightness"), () => (Current().Brightness ?? Shared().Brightness) * 100,
                v => editor.SetSpotlightOverrides(id, Current() with { Brightness = v / 100 }), 0, 100, 1, "%"),
            EditorUI.Toggle(editor, L("Use individual colour"), () => Current().Color is not null,
                v => editor.SetSpotlightOverrides(id, Current() with { Color = v ? Shared().Color : null })),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Red"), () => Color().X * 100,
                v => editor.SetSpotlightOverrides(id, Current() with { Color = Color() with { X = v / 100 } }), 0, 100, 1, "%"),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Green"), () => Color().Y * 100,
                v => editor.SetSpotlightOverrides(id, Current() with { Color = Color() with { Y = v / 100 } }), 0, 100, 1, "%"),
            Current().Color is null ? null : EditorUI.ValueSlider(editor, L("Blue"), () => Color().Z * 100,
                v => editor.SetSpotlightOverrides(id, Current() with { Color = Color() with { Z = v / 100 } }), 0, 100, 1, "%"),
            !moving ? null : EditorUI.NumberField(editor, L("Target X (across stage)"), () => Target().X,
                v => editor.SetSpotlightOverrides(id, Current() with { Target = Target() with { X = v } }), -100, 100),
            !moving ? null : EditorUI.NumberField(editor, L("Target Y (depth)"), () => Target().Y,
                v => editor.SetSpotlightOverrides(id, Current() with { Target = Target() with { Y = v } }), -100, 100),
            !moving ? null : EditorUI.NumberField(editor, L("Target Z (height)"), () => Target().Z,
                v => editor.SetSpotlightOverrides(id, Current() with { Target = Target() with { Z = v } }), 0, 100),
            !moving ? null : UI.Button(L("Reset Spotlight Target"),
                () => editor.SetSpotlightOverrides(id, Current() with { Target = null })));
    }

    FrameworkElement MoverControls()
    {
        var picker = UI.Picker(FixtureRoles.Movers, _mover.Role, RoleName, _mover.Select);
        var fields = EditorUI.Keyed([editor, _mover],
            () => $"{editor.RigName}\u001f{_mover.Role}\u001f{editor.Doc.TryMoverSettings(_mover.Role, out _)}",
            MoverFields);
        var content = UI.VStack(8, UI.Row(L("Mover role"), picker), fields);
        var scroll = UI.Scroll(content);
        scroll.MaxHeight = 250;
        return new Expander { Header = L("Mover role settings"), Content = scroll };
    }

    UIElement MoverFields()
    {
        var role = _mover.Role;
        if (!editor.Doc.TryMoverSettings(role, out _))
        {
            var canReset = editor.Doc.Raw.GetValueOrDefault("mover_roles")?.Object is not null;
            return UI.VStack(8,
                UI.Text(L("These saved mover settings are invalid. Reset this role or repair the rig file before editing."))
                    .Foreground(Tint.Orange).Wrap(),
                canReset ? UI.Button(L("Reset Mover Role Settings"), () => editor.ResetMoverSettings(role)) : null);
        }
        MoverRoleSettings Current()
        {
            if (!editor.Doc.TryMoverSettings(role, out var settings))
                throw new InvalidOperationException("The saved mover settings became invalid.");
            return settings;
        }
        return UI.VStack(8,
            role == "primary_mover" ? null : EditorUI.Picker(editor, L("Movement style"), FixtureRoles.MovementStyles,
                () => Current().Style, StyleName, v => editor.SetMoverSettings(role, Current() with { Style = v })),
            EditorUI.ValueSlider(editor, L("Movement range"), () => Current().Range * 100,
                v => editor.SetMoverSettings(role, Current() with { Range = v / 100 }), 25, 150, 5, "%"),
            EditorUI.ValueSlider(editor, L("Movement speed"), () => Current().Speed * 100,
                v => editor.SetMoverSettings(role, Current() with { Speed = v / 100 }), 25, 200, 5, "%"),
            EditorUI.ValueSlider(editor, L("Movement phase"), () => Current().Phase,
                v => editor.SetMoverSettings(role, Current() with { Phase = v }), 0, 8, 0.25, L(" beats")),
            UI.Text(L("Settings apply to this role across the rig. Changes take effect when the show is loaded."))
                .Secondary().Wrap(),
            UI.Text(L("Some special movements and shows keep their own timing. Flowing paths use their own beat clock."))
                .Secondary().Wrap());
    }

    static string StyleName(string style) => style switch
    {
        "auto" => L("Automatic"),
        "follow" => L("Follow"),
        "mirror" => L("Mirror"),
        "opposite" => L("Opposite"),
        "complement" => L("Complement"),
        "independent" => L("Independent"),
        _ => style,
    };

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
