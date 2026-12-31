namespace AmadeusKit;

public enum RoleCompatibility { Compatible, Incompatible, Unknown }

public sealed record RoleAssignment(IReadOnlyList<string> Apply, IReadOnlyList<string> Skipped,
                                    IReadOnlyList<string> Unknown, IReadOnlyList<string> Incompatible);

public sealed record MoverRoleSettings(double Range, double Speed, double Phase, string Style);
public sealed record SpotlightLook(Vec3 Color, double Brightness);
public sealed record SpotlightOverrides(Vec3? Color = null, double? Brightness = null, Vec3? Target = null);
public sealed record RoomLook(Vec3 Color, double Brightness);
public sealed record RoomOverrides(Vec3? Color = null, double? Brightness = null);

public static class FixtureRoles
{
    public static readonly string[] Movers = ["primary_mover", "secondary_mover", "tertiary_mover"];
    public static readonly string[] Spotlights = ["primary_spot", "secondary_spot", "tertiary_spot"];
    public static readonly string[] MovementStyles = ["auto", "follow", "mirror", "opposite", "complement", "independent"];
    public static readonly string[] All =
    [
        "default", "primary_mover", "secondary_mover", "tertiary_mover",
        "primary_wash", "secondary_wash", "tertiary_wash",
        "primary_spot", "secondary_spot", "tertiary_spot",
        "effect", "laser", "strobe", "blinder", "room",
    ];

    public static MoverRoleSettings MoverDefaults(string role) => role switch
    {
        "primary_mover" => new(1, 1, 0, "auto"),
        "secondary_mover" => new(0.75, 1, 0.5, "auto"),
        "tertiary_mover" => new(0.5, 0.75, 1, "auto"),
        _ => throw new ArgumentException("Unknown mover role.", nameof(role)),
    };

    public static bool Valid(MoverRoleSettings s) =>
        double.IsFinite(s.Range) && s.Range is >= 0.25 and <= 1.5
        && double.IsFinite(s.Speed) && s.Speed is >= 0.25 and <= 2
        && double.IsFinite(s.Phase) && s.Phase is >= 0 and <= 8 && MovementStyles.Contains(s.Style);

    public static SpotlightLook SpotlightDefaults(string role) => role switch
    {
        "primary_spot" => new(new Vec3(1, 0.9, 0.8), 0.7),
        "secondary_spot" => new(new Vec3(1, 0.9, 0.8), 0.5),
        "tertiary_spot" => new(new Vec3(1, 0.9, 0.8), 0.3),
        _ => throw new ArgumentException("Unknown spotlight role.", nameof(role)),
    };

    static bool Between(double value, double min, double max) => double.IsFinite(value) && value >= min && value <= max;
    static bool ColorValid(Vec3 c) => Between(c.X, 0, 1) && Between(c.Y, 0, 1) && Between(c.Z, 0, 1);
    public static bool Valid(SpotlightLook look) => ColorValid(look.Color) && Between(look.Brightness, 0, 1);
    public static bool Valid(SpotlightOverrides value) =>
        (value.Color is not { } c || ColorValid(c))
        && (value.Brightness is not { } b || Between(b, 0, 1))
        && (value.Target is not { } t || (Between(t.X, -100, 100) && Between(t.Y, -100, 100) && Between(t.Z, 0, 100)));
    public static bool Valid(RoomLook look) => ColorValid(look.Color) && Between(look.Brightness, 0, 1);
    public static bool Valid(RoomOverrides value) =>
        (value.Color is not { } c || ColorValid(c)) && (value.Brightness is not { } b || Between(b, 0, 1));

    public static RoleCompatibility Compatibility(string role, FixtureDefinition? definition, string mode)
    {
        if (!All.Contains(role)) throw new ArgumentException("Unknown fixture role.", nameof(role));
        if (definition is null) return RoleCompatibility.Unknown;
        if (role == "default") return RoleCompatibility.Compatible;
        if (definition.Kind == "smoke") return RoleCompatibility.Incompatible;
        if (role == "room")
            return definition.Kind is "par" or "par_bar"
                && !definition.IsMoving && !definition.IsEffectLight
                && definition.Inert.Length == 0
                && definition.Modes.GetValueOrDefault(mode)?.Any(c =>
                    c.GetValueOrDefault("attr")?.String is { } a
                    && (a.Contains("laser", StringComparison.Ordinal) || a.StartsWith("pan", StringComparison.Ordinal)
                        || a.StartsWith("tilt", StringComparison.Ordinal) || a.StartsWith("fog", StringComparison.Ordinal))) != true
                && !System.Text.RegularExpressions.Regex.IsMatch(definition.Model,
                    @"magic|derby|moon ?flower|kaleido|mushroom|butterfly|\d[ -]?in[ -]?1|effect|laser",
                    System.Text.RegularExpressions.RegexOptions.IgnoreCase)
                && definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind is not "par") != true
                ? RoleCompatibility.Compatible : RoleCompatibility.Incompatible;
        if (role.EndsWith("_mover", StringComparison.Ordinal))
            return definition.IsMoving || definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind == "moving_head") == true
                ? RoleCompatibility.Compatible : RoleCompatibility.Incompatible;
        if (Spotlights.Contains(role))
            return (definition.Kind is "par" or "par_bar" or "moving_head" or "moving_bar"
                    && !definition.IsEffectLight && !definition.IsTube)
                || definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind is "par" or "moving_head") == true
                ? RoleCompatibility.Compatible : RoleCompatibility.Incompatible;
        if (role is "laser")
            return definition.Kind == "laser" || definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind == "laser") == true
                ? RoleCompatibility.Compatible : RoleCompatibility.Unknown;
        if (role is "strobe" or "blinder")
            return definition.Kind == role || definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind == role) == true
                ? RoleCompatibility.Compatible : RoleCompatibility.Unknown;
        return RoleCompatibility.Compatible;
    }

    public static RoleAssignment Assignment(IReadOnlyList<(string Id, RoleCompatibility Compatibility)> fixtures)
    {
        var skipped = fixtures.Count > 1
            ? fixtures.Where(f => f.Compatibility == RoleCompatibility.Incompatible).Select(f => f.Id).ToArray() : [];
        return new RoleAssignment(
            fixtures.Where(f => !skipped.Contains(f.Id)).Select(f => f.Id).ToArray(),
            skipped,
            fixtures.Where(f => f.Compatibility == RoleCompatibility.Unknown).Select(f => f.Id).ToArray(),
            fixtures.Where(f => f.Compatibility == RoleCompatibility.Incompatible).Select(f => f.Id).ToArray());
    }
}
