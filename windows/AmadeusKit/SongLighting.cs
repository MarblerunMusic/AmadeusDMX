using System.Text.Json;
using System.Text.Json.Serialization;
using static AmadeusKit.Strings;

namespace AmadeusKit;

public sealed record SongLightingSettings(
    [property: JsonPropertyName("intensity")] int Intensity,
    [property: JsonPropertyName("movement")] string Movement,
    [property: JsonPropertyName("sequencing")] string Sequencing,
    [property: JsonPropertyName("ambience")] string Ambience)
{
    /// Which versions to prepare, not settings stored in the regular lighting show.
    [JsonIgnore] public bool Regular { get; init; } = true;
    [JsonIgnore] public bool Timecode { get; init; }
    [JsonIgnore] public string Director { get; init; } = "set";
    [JsonIgnore] public bool Blank { get; init; }

    /// What the show engine gets besides the workspace's own (the OpenAI key, the Ollama host): the set's director
    /// needs it here too.
    [JsonIgnore] public IReadOnlyDictionary<string, string>? Environment { get; init; }

    [JsonIgnore]
    public bool Valid => Intensity is >= 1 and <= 5 && Movement is "auto" or "flowing" or "beat"
        && Sequencing is "auto" or "boost" && Ambience is "off" or "on" && (Regular || Timecode)
        && (!Blank || Regular)
        && (Director is "set" or "rules" or "openai" || Director.StartsWith("ollama:", StringComparison.Ordinal)
            && !string.IsNullOrWhiteSpace(Director["ollama:".Length..]));
}

public sealed record SongLightingSelection(
    [property: JsonPropertyName("rig")] string Rig,
    [property: JsonPropertyName("set")] string Set);

public sealed class SongLightingTarget : Observable
{
    SongLightingSelection _selection = new("", "");
    public SongLightingSelection Selection { get => _selection; private set => Set(ref _selection, value); }

    public void Choose(SongLightingSelection selection)
    {
        ArgumentNullException.ThrowIfNull(selection);
        Selection = selection;
    }

    public void FollowShow(string rig, string set) => Choose(new(rig, set));

    public static bool AllowsAccess(bool live, SongLightingSelection active, SongLightingSelection? editing)
        => !live || editing is { Rig.Length: > 0, Set.Length: > 0 } && editing != active;
}

public sealed record SongLightingInfo(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("rig")] string Rig,
    [property: JsonPropertyName("rig_label")] string RigLabel,
    [property: JsonPropertyName("song_key")] string SongKey,
    [property: JsonPropertyName("revision")] string? Revision,
    [property: JsonPropertyName("settings")] SongLightingSettings? Settings);

public sealed record SongLightingGenerationResult(string? Revision, bool Regular, bool Timecode);

public sealed record SongLightingField(
    [property: JsonPropertyName("name")] string Name,
    [property: JsonPropertyName("choices")] string[] Choices)
{
    [JsonPropertyName("unavailable")] public string[] Unavailable { get; init; } = [];
}

public sealed record SongLightingCell(
    [property: JsonPropertyName("manual")] bool Manual,
    [property: JsonPropertyName("value")] string? Value,
    [property: JsonPropertyName("generated")] string[] Generated);

public sealed record SongLightingEditorData(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("rig")] string Rig,
    [property: JsonPropertyName("rig_label")] string RigLabel,
    [property: JsonPropertyName("revision")] string Revision,
    [property: JsonPropertyName("fields")] SongLightingField[] Fields,
    [property: JsonPropertyName("sections")] Dictionary<string, SongLightingCell>[] Sections)
{
    [JsonPropertyName("settings")] public SongLightingSettings Settings { get; init; } = new(2, "auto", "auto", "off");
    [JsonPropertyName("review")] public string[] Review { get; init; } = [];
}

public sealed record SongLightingOperation(
    [property: JsonPropertyName("sections")] int[] Sections,
    [property: JsonPropertyName("field")] string Field,
    [property: JsonPropertyName("inherit")] bool Inherit,
    [property: JsonPropertyName("value")] string? Value);

public sealed record SongLightingVersion(
    [property: JsonPropertyName("revision")] string Revision,
    [property: JsonPropertyName("settings")] SongLightingSettings Settings,
    [property: JsonPropertyName("manual_sections")] int ManualSections);

public sealed record SongLightingHistory(
    [property: JsonPropertyName("ok")] bool Ok,
    [property: JsonPropertyName("rig")] string Rig,
    [property: JsonPropertyName("rig_label")] string RigLabel,
    [property: JsonPropertyName("revision")] string Revision,
    [property: JsonPropertyName("fingerprint")] string? Fingerprint,
    [property: JsonPropertyName("versions")] SongLightingVersion[] Versions);

public static class SongLighting
{
    public sealed record RigCopy(
        [property: JsonPropertyName("rig")] string Rig,
        [property: JsonPropertyName("label")] string Label,
        [property: JsonPropertyName("revision")] string Revision)
    {
        [JsonPropertyName("review")] public string[] Review { get; init; } = [];
        [JsonPropertyName("error")] public string Error { get; init; } = "";
        [JsonPropertyName("target")] public string Target { get; init; } = "";
    }

    public static async Task<RigCopy[]> RigCopies(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, CancellationToken cancellation)
    {
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song",
            JsonSerializer.Serialize(new { action = "rig_copies", snapshot, selection }), cancellation);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("copies", out var items))
            throw new JsonException("Invalid lighting copy response.");
        var copies = items.Deserialize<RigCopy[]>() ?? throw new JsonException("Missing lighting copies.");
        if (copies.Any(item => item is null || string.IsNullOrWhiteSpace(item.Rig)
            || string.IsNullOrWhiteSpace(item.Label) || string.IsNullOrWhiteSpace(item.Revision)
            || item.Review is null || item.Error is null || item.Target is null
            || item.Error.Length == 0 && string.IsNullOrWhiteSpace(item.Target)
            || item.Review.Any(string.IsNullOrWhiteSpace)))
            throw new JsonException("Invalid lighting copy candidates.");
        return copies;
    }

    public static async Task CopyRig(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, RigCopy source, CancellationToken cancellation)
    {
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song",
            JsonSerializer.Serialize(new { action = "copy_rig", snapshot, selection, source_rig = source.Rig,
                revision = source.Revision, target = source.Target }), cancellation);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("revision", out var revision)
            || revision.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(revision.GetString()))
            throw new JsonException("Invalid lighting copy result.");
    }

    public static async Task RecoverLocation(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongRecoveryCandidate source, CancellationToken cancellation)
    {
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song",
            JsonSerializer.Serialize(new { action = "recover_location", snapshot, location = source.Location,
                revisions = source.LightingRevisions }), cancellation);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("recovered", out var recovered)
            || !recovered.TryGetInt32(out var count) || count != source.LightingRevisions.Count)
            throw new JsonException("Incomplete lighting location recovery.");
    }

    public static async Task<SongLightingInfo> Inspect(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { action = "inspect", snapshot, selection });
        return ParseInfo(await SongPreview.Run(workspace, path, "amadeus.show.prepare_song", request, cancellation));
    }

    public static async Task<SongLightingGenerationResult> Generate(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongPreviewSection[] expectedRows, SongLightingSelection selection, SongLightingInfo opened,
        SongLightingSettings settings)
    {
        if (!settings.Valid) throw new ArgumentException("Invalid lighting show settings.", nameof(settings));
        var request = JsonSerializer.Serialize(new
        {
            action = "generate", snapshot, expected_rows = expectedRows, selection, settings,
            rig = opened.Rig, revision = opened.Revision, regular = settings.Regular, timecode = settings.Timecode,
            director = settings.Director == "set" ? null : settings.Director,
            blank = settings.Blank,
        });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.prepare_song", request, CancellationToken.None,
            settings.Environment);
        return ParseGeneration(json, settings);
    }

    internal static SongLightingGenerationResult ParseGeneration(string json, SongLightingSettings settings)
    {
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("revision", out var revision)
            || !document.RootElement.TryGetProperty("regular", out var regular)
            || regular.ValueKind is not (JsonValueKind.True or JsonValueKind.False)
            || regular.GetBoolean() != settings.Regular
            || !document.RootElement.TryGetProperty("timecode", out var timecode)
            || timecode.ValueKind is not (JsonValueKind.True or JsonValueKind.False)
            || !document.RootElement.TryGetProperty("timecode_error", out var timecodeError)
            || timecodeError.ValueKind is not (JsonValueKind.Null or JsonValueKind.String)
            || timecodeError.ValueKind == JsonValueKind.String && string.IsNullOrWhiteSpace(timecodeError.GetString())
            || settings.Regular && (revision.ValueKind != JsonValueKind.String
                || string.IsNullOrWhiteSpace(revision.GetString()))
            || !settings.Regular && revision.ValueKind != JsonValueKind.Null)
            throw new JsonException("Invalid lighting generation response.");
        ThrowTimecodeError(document.RootElement);
        if (timecode.GetBoolean() != settings.Timecode)
            throw new JsonException("Invalid lighting generation response.");
        return new(settings.Regular ? revision.GetString() : null, regular.GetBoolean(), timecode.GetBoolean());
    }

    /// After the sections were saved: moves the regular show onto them and writes the timecode show again.
    public static async Task<bool> Follow(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, IReadOnlyDictionary<string, string>? environment = null)
    {
        var request = JsonSerializer.Serialize(new { action = "follow", snapshot, selection });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.prepare_song", request, CancellationToken.None,
            environment);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("show", out var show)
            || show.ValueKind is not (JsonValueKind.True or JsonValueKind.False))
            throw new JsonException("Invalid lighting update response.");
        ThrowTimecodeError(document.RootElement);
        return show.GetBoolean();
    }

    static void ThrowTimecodeError(JsonElement response)
    {
        if (response.TryGetProperty("timecode_error", out var error) && error.ValueKind == JsonValueKind.String)
            throw new InvalidOperationException(L("The show was saved, but the timecode show could not be written: {0}",
                error.GetString() ?? ""));
    }

    internal static SongLightingInfo ParseInfo(string json)
    {
        var info = JsonSerializer.Deserialize<SongLightingInfo>(json) ?? throw new JsonException("Empty lighting response.");
        if (!info.Ok || string.IsNullOrWhiteSpace(info.Rig) || string.IsNullOrWhiteSpace(info.RigLabel)
            || string.IsNullOrWhiteSpace(info.SongKey)
            || info.Revision is not null && string.IsNullOrWhiteSpace(info.Revision)
            || (info.Revision is null) != (info.Settings is null) || info.Settings is { Valid: false })
            throw new JsonException("Invalid lighting response.");
        return info;
    }

    public static async Task<SongLightingEditorData> OpenEditor(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, int sectionCount, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { action = "open", snapshot, selection });
        return ParseEditor(await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, cancellation), sectionCount);
    }

    internal static SongLightingEditorData ParseEditor(string json, int sectionCount)
    {
        var data = JsonSerializer.Deserialize<SongLightingEditorData>(json) ?? throw new JsonException("Empty lighting editor response.");
        if (!data.Ok || string.IsNullOrWhiteSpace(data.Rig) || string.IsNullOrWhiteSpace(data.RigLabel)
            || string.IsNullOrWhiteSpace(data.Revision) || data.Fields is null || data.Sections is null
            || data.Review is null || data.Review.Any(string.IsNullOrWhiteSpace)
            || data.Sections.Length != sectionCount || data.Fields.Any(field => field is null
                || string.IsNullOrWhiteSpace(field.Name) || field.Choices is null || field.Choices.Length == 0
                || field.Choices.Any(value => value is null || field.Name != "featured" && string.IsNullOrWhiteSpace(value))
                || field.Choices.Distinct().Count() != field.Choices.Length || field.Unavailable is null
                || field.Unavailable.Any(value => !field.Choices.Contains(value))
                || field.Unavailable.Distinct().Count() != field.Unavailable.Length)
            || data.Fields.Select(field => field.Name).Distinct().Count() != data.Fields.Length || !data.Settings.Valid)
            throw new JsonException("Invalid lighting editor response.");
        foreach (var section in data.Sections)
        {
            if (section is null || section.Count != data.Fields.Length)
                throw new JsonException("Invalid lighting editor section.");
            foreach (var field in data.Fields)
                if (!section.TryGetValue(field.Name, out var cell) || cell is null || cell.Generated is null
                    || cell.Generated.Length == 0 || cell.Generated.Any(value => !field.Choices.Contains(value))
                    || !cell.Manual && cell.Value is not null
                    || cell.Value is not null && !field.Choices.Contains(cell.Value))
                    throw new JsonException("Invalid lighting editor value.");
        }
        return data;
    }

    public static async Task<string> SaveEditor(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, SongLightingEditorData opened, SongLightingOperation[] operations)
    {
        var request = JsonSerializer.Serialize(new
        {
            action = "save", snapshot, selection, rig = opened.Rig, revision = opened.Revision, operations,
        });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, CancellationToken.None);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("revision", out var revision)
            || revision.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(revision.GetString()))
            throw new JsonException("Invalid lighting editor save response.");
        return revision.GetString()!;
    }

    public static async Task<SongLightingOperation[]> Fill(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, SongLightingEditorData opened, int[] sections, string[] fields,
        SongLightingOperation[] operations, SongLightingSettings settings, bool rules, CancellationToken cancellation)
    {
        if (!settings.Valid || settings.Ambience != "off") throw new ArgumentException("Invalid section fill settings.");
        var request = JsonSerializer.Serialize(new
        {
            action = "fill", snapshot, selection, rig = opened.Rig, revision = opened.Revision,
            sections, fields, operations, settings, director = rules ? "rules" : "openai",
        });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, cancellation, settings.Environment);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("operations", out var result))
            throw new JsonException("Invalid lighting fill response.");
        var filled = result.Deserialize<SongLightingOperation[]>() ?? throw new JsonException("Empty lighting fill response.");
        if (filled.Length != sections.Length * fields.Length || filled.Any(item => item is null
            || item.Sections is null || item.Sections.Length != 1 || !sections.Contains(item.Sections[0])
            || !fields.Contains(item.Field) || item.Inherit || item.Value is null)
            || filled.Select(item => (item.Sections[0], item.Field)).Distinct().Count() != filled.Length)
            throw new JsonException("Invalid selected lighting fill.");
        try { new SongLightingDraft(opened).Apply(filled); }
        catch (ArgumentException e) { throw new JsonException("Invalid returned lighting choice.", e); }
        return filled;
    }

    public static async Task<string> KeepSettings(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, SongLightingEditorData opened, SongLightingSettings settings)
    {
        if (!settings.Valid) throw new ArgumentException("Invalid lighting show settings.");
        var request = JsonSerializer.Serialize(new
        {
            action = "settings", snapshot, selection, rig = opened.Rig, revision = opened.Revision, settings,
        });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, CancellationToken.None);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("revision", out var revision)
            || revision.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(revision.GetString()))
            throw new JsonException("Invalid saved lighting settings response.");
        return revision.GetString()!;
    }

    public static async Task<SongLightingHistory> History(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, CancellationToken cancellation)
    {
        var request = JsonSerializer.Serialize(new { action = "history", snapshot, selection });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, cancellation);
        var data = JsonSerializer.Deserialize<SongLightingHistory>(json) ?? throw new JsonException("Empty lighting history.");
        if (!data.Ok || string.IsNullOrWhiteSpace(data.Rig) || string.IsNullOrWhiteSpace(data.RigLabel)
            || string.IsNullOrWhiteSpace(data.Revision) || data.Fingerprint is not null
                && (data.Fingerprint.Length != 64 || data.Fingerprint.Any(character => !Uri.IsHexDigit(character)))
            || data.Versions is null || data.Versions.Any(item => item is null || string.IsNullOrWhiteSpace(item.Revision)
                || item.Settings is null || !item.Settings.Valid || item.ManualSections < 0)
            || data.Versions.Select(item => item.Revision).Distinct().Count() != data.Versions.Length)
            throw new JsonException("Invalid lighting history.");
        return data;
    }

    public static async Task Restore(Workspace workspace, string path, SongEditSnapshot snapshot,
        SongLightingSelection selection, SongLightingHistory history, string revision)
    {
        var request = JsonSerializer.Serialize(new
        {
            action = "restore", snapshot, selection, rig = history.Rig,
            expected = history.Revision, fingerprint = history.Fingerprint, revision,
        });
        var json = await SongPreview.Run(workspace, path, "amadeus.show.edit_song", request, CancellationToken.None);
        using var document = JsonDocument.Parse(json);
        if (!document.RootElement.TryGetProperty("ok", out var ok) || ok.ValueKind != JsonValueKind.True
            || !document.RootElement.TryGetProperty("revision", out var savedRevision)
            || savedRevision.ValueKind != JsonValueKind.String || string.IsNullOrWhiteSpace(savedRevision.GetString()))
            throw new JsonException("Invalid lighting recovery response.");
    }
}
