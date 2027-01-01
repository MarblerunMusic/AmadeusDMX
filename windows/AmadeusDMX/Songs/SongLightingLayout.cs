using static AmadeusKit.Strings;

namespace AmadeusDMX;

static class SongLightingLayout
{
    static readonly (string Title, string[] Fields)[] Groups =
    [
        ("Moment", ["intensity", "palette"]),
        ("PARs", ["par_base", "par_accent", "trigger"]),
        ("Moving heads", ["head_light", "movement", "formation", "aim", "head_color", "beam_fx",
            "gobo_style", "zoom", "dynamics", "move_clock", "head_trigger"]),
        ("Groups", ["grouping", "featured", "movement2", "formation2", "layer_split", "base_glow"]),
        ("More", ["wall_cells", "fog"]),
    ];

    public static (string Title, SongLightingField[] Fields)[] Arrange(SongLightingField[] fields)
    {
        var known = Groups.SelectMany(group => group.Fields).ToHashSet();
        var shared = Groups.Select((group, index) =>
        {
            var ordered = group.Fields.Select(name => fields.FirstOrDefault(field => field.Name == name))
                .OfType<SongLightingField>().ToList();
            if (index == Groups.Length - 1)
                ordered.AddRange(fields.Where(field => !known.Contains(field.Name) && !field.Name.Contains("__")));
            return (group.Title, ordered.ToArray());
        }).Where(group => group.Item2.Length > 0);
        var roles = new (string Role, string Title)[]
        {
            ("primary_mover", L("Primary movers")), ("secondary_mover", L("Secondary movers")), ("tertiary_mover", L("Tertiary movers")),
            ("primary_wash", L("Primary washes")), ("secondary_wash", L("Secondary washes")), ("tertiary_wash", L("Tertiary washes")),
            ("primary_spot", L("Primary spotlights")), ("secondary_spot", L("Secondary spotlights")), ("tertiary_spot", L("Tertiary spotlights")),
        };
        return [.. shared, .. roles.Select(role =>
            (role.Title, fields.Where(field => field.Name.StartsWith(role.Role + "__", StringComparison.Ordinal)).ToArray()))
            .Where(group => group.Item2.Length > 0)];
    }
}
