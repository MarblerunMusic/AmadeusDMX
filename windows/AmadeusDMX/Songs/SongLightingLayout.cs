namespace AmadeusDMX;

static class SongLightingLayout
{
    static readonly (string Title, string[] Fields)[] Groups =
    [
        ("Moment", ["intensity", "palette"]),
        ("PARs", ["par_base", "par_accent", "trigger"]),
        ("Moving heads", ["head_light", "movement", "formation", "aim", "head_color", "beam_fx",
            "gobo_style", "dynamics", "move_clock", "head_trigger"]),
        ("Groups", ["grouping", "featured", "movement2", "formation2", "layer_split", "base_glow"]),
        ("More", ["wall_cells", "fog"]),
    ];

    public static (string Title, SongLightingField[] Fields)[] Arrange(SongLightingField[] fields)
    {
        var known = Groups.SelectMany(group => group.Fields).ToHashSet();
        return Groups.Select((group, index) =>
        {
            var ordered = group.Fields.Select(name => fields.FirstOrDefault(field => field.Name == name))
                .OfType<SongLightingField>().ToList();
            if (index == Groups.Length - 1) ordered.AddRange(fields.Where(field => !known.Contains(field.Name)));
            return (group.Title, ordered.ToArray());
        }).Where(group => group.Item2.Length > 0).ToArray();
    }
}
