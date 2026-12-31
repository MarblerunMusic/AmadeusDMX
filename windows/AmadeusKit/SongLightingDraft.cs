namespace AmadeusKit;

public sealed record SongLightingValue(bool Manual, string? Value);

public sealed class SongLightingDraft(SongLightingEditorData data)
{
    Dictionary<(int Section, string Field), SongLightingValue> _changes = [];
    readonly Stack<Dictionary<(int Section, string Field), SongLightingValue>> _undo = [], _redo = [];

    public SongLightingEditorData Data { get; private set; } = data;
    public bool Dirty => _changes.Count > 0;
    public bool CanUndo => _undo.Count > 0;
    public bool CanRedo => _redo.Count > 0;

    SongLightingValue Original(int section, string field)
    {
        var cell = Data.Sections[section][field];
        return new SongLightingValue(cell.Manual, cell.Value);
    }

    public SongLightingValue Get(int section, string field) =>
        _changes.TryGetValue((section, field), out var value) ? value : Original(section, field);

    public void Set(IEnumerable<int> sections, string field, SongLightingValue value)
    {
        Apply([new SongLightingOperation([.. sections.Distinct()], field, !value.Manual, value.Value)]);
    }

    public void Apply(IEnumerable<SongLightingOperation> operations)
    {
        var next = new Dictionary<(int Section, string Field), SongLightingValue>(_changes);
        foreach (var operation in operations)
        {
            var definition = Data.Fields.FirstOrDefault(item => item.Name == operation.Field);
            if (operation.Sections.Length == 0 || operation.Sections.Distinct().Count() != operation.Sections.Length
                || operation.Sections.Any(index => index < 0 || index >= Data.Sections.Length)
                || definition is null || operation.Inherit && operation.Value is not null
                || operation.Value is not null && (!definition.Choices.Contains(operation.Value)
                    || definition.Unavailable.Contains(operation.Value)))
                throw new ArgumentException("Invalid section lighting change.");
            var value = new SongLightingValue(!operation.Inherit, operation.Value);
            foreach (var section in operation.Sections)
            {
                if (value == Original(section, operation.Field)) next.Remove((section, operation.Field));
                else next[(section, operation.Field)] = value;
            }
        }
        if (next.Count == _changes.Count && next.All(item => _changes.TryGetValue(item.Key, out var old) && old == item.Value))
            return;
        _undo.Push(_changes);
        _changes = next;
        _redo.Clear();
    }

    public string[] MissingFields(int section) =>
        [.. Data.Fields.Where(field => Get(section, field.Name) is { Manual: true, Value: null }
            && Required(section, field.Name)).Select(field => field.Name)];

    bool Required(int section, string field)
    {
        var separator = field.IndexOf("__", StringComparison.Ordinal);
        if (separator >= 0)
        {
            var prefix = field[..(separator + 2)];
            var enabled = Get(section, prefix + "enabled");
            if (field != prefix + "enabled" && (enabled is { Manual: true, Value: "false" }
                || !enabled.Manual && Data.Sections[section][prefix + "enabled"].Generated.All(value => value == "false")))
                return false;
            var name = field[(separator + 2)..];
            if (name == "gobo_style")
            {
                var beam = prefix + "beam_fx";
                return Data.Sections[section].ContainsKey(beam) && (Get(section, beam) is { Manual: true, Value: { } fx }
                    ? fx.StartsWith("gobo", StringComparison.Ordinal)
                    : Data.Sections[section][beam].Generated.Any(value => value.StartsWith("gobo", StringComparison.Ordinal)));
            }
            return true;
        }
        string[] Values(string name) => !Data.Sections[section].ContainsKey(name) ? []
            : Get(section, name) is { Manual: true, Value: { } value } ? [value]
            : Data.Sections[section][name].Generated;
        return field switch
        {
            "gobo_style" => Values("beam_fx").Any(value => value.StartsWith("gobo", StringComparison.Ordinal)),
            "movement2" or "formation2" => Values("grouping").Contains("split"),
            "featured" => Values("grouping").Any(value => value is "solo" or "split")
                || Values("layer_split").Contains("featured"),
            "base_glow" => Values("layer_split").Any(value => value != "none"),
            "laser_move" or "laser_color" => Values("laser_look").Any(value => value != "off"),
            _ => true,
        };
    }

    public void Undo()
    {
        if (!_undo.TryPop(out var previous)) return;
        _redo.Push(_changes);
        _changes = previous;
    }

    public void Redo()
    {
        if (!_redo.TryPop(out var next)) return;
        _undo.Push(_changes);
        _changes = next;
    }

    public SongLightingOperation[] Operations() =>
        [.. _changes.OrderBy(item => item.Key.Field).ThenBy(item => item.Key.Section)
            .GroupBy(item => (item.Key.Field, item.Value))
            .Select(group => new SongLightingOperation(
                [.. group.Select(item => item.Key.Section)], group.Key.Field, !group.Key.Value.Manual, group.Key.Value.Value))];

    public void Accept(string revision)
    {
        if (string.IsNullOrWhiteSpace(revision)) throw new ArgumentException("A saved revision is required.", nameof(revision));
        var sections = Data.Sections.Select(section => new Dictionary<string, SongLightingCell>(section)).ToArray();
        foreach (var (key, value) in _changes)
            sections[key.Section][key.Field] = sections[key.Section][key.Field] with { Manual = value.Manual, Value = value.Value };
        Data = Data with { Revision = revision, Sections = sections };
        _changes.Clear();
        _undo.Clear();
        _redo.Clear();
    }

    public void Discard()
    {
        _changes.Clear();
        _undo.Clear();
        _redo.Clear();
    }
}
