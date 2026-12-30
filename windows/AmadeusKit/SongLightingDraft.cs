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
        var chosen = sections.Distinct().ToArray();
        var definition = Data.Fields.FirstOrDefault(item => item.Name == field);
        if (chosen.Length == 0 || chosen.Any(index => index < 0 || index >= Data.Sections.Length)
            || definition is null || !value.Manual && value.Value is not null
            || value.Value is not null && !definition.Choices.Contains(value.Value))
            throw new ArgumentException("Invalid section lighting change.");
        var next = new Dictionary<(int Section, string Field), SongLightingValue>(_changes);
        foreach (var section in chosen)
        {
            if (value == Original(section, field)) next.Remove((section, field));
            else next[(section, field)] = value;
        }
        if (next.Count == _changes.Count && next.All(item => _changes.TryGetValue(item.Key, out var old) && old == item.Value))
            return;
        _undo.Push(_changes);
        _changes = next;
        _redo.Clear();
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
