namespace AmadeusKit;

public enum RoleCompatibility { Compatible, Incompatible, Unknown }

public sealed record RoleAssignment(IReadOnlyList<string> Apply, IReadOnlyList<string> Skipped,
                                    IReadOnlyList<string> Unknown, IReadOnlyList<string> Incompatible);

public static class FixtureRoles
{
    public static readonly string[] All =
    [
        "default", "primary_mover", "secondary_mover", "tertiary_mover",
        "primary_wash", "secondary_wash", "tertiary_wash",
        "primary_spot", "secondary_spot", "tertiary_spot",
        "effect", "laser", "strobe", "blinder", "room",
    ];

    public static RoleCompatibility Compatibility(string role, FixtureDefinition? definition, string mode)
    {
        if (!All.Contains(role)) throw new ArgumentException("Unknown fixture role.", nameof(role));
        if (definition is null) return RoleCompatibility.Unknown;
        if (role == "default") return RoleCompatibility.Compatible;
        if (definition.Kind == "smoke") return RoleCompatibility.Incompatible;
        if (role.EndsWith("_mover", StringComparison.Ordinal))
            return definition.IsMoving || definition.Parts.GetValueOrDefault(mode)?.Any(p => p.Kind == "moving_head") == true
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
