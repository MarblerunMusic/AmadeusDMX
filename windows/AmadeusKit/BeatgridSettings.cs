using System.Text.Json;

namespace AmadeusKit;

public sealed partial record Workspace
{
    string BeatgridSettingsFile => Path.Combine(Data, "config", "beatgrid.json");

    (bool Enabled, string Source) ReadBeatgridSettings()
    {
        byte[] bytes;
        try { bytes = File.ReadAllBytes(BeatgridSettingsFile); }
        catch (FileNotFoundException) { return (true, "virtualdj"); }
        catch (DirectoryNotFoundException) { return (true, "virtualdj"); }
        using var document = JsonDocument.Parse(bytes);
        if (document.RootElement.ValueKind != JsonValueKind.Object
            || !document.RootElement.TryGetProperty("lighting", out var value) || value.ValueKind != JsonValueKind.String)
            throw new JsonException("Invalid beatgrid setting.");
        var enabled = value.GetString() switch
        {
            "virtualdj" => true,
            "amadeus" => false,
            _ => throw new JsonException("Invalid beatgrid setting."),
        };
        var source = document.RootElement.TryGetProperty("source", out var selected) && selected.ValueKind == JsonValueKind.String
            ? selected.GetString() : document.RootElement.TryGetProperty("source", out _) ? null : "virtualdj";
        if (source is not ("virtualdj" or "mixxx" or "djay")) throw new JsonException("Invalid beatgrid source.");
        return (enabled, source);
    }

    public bool UseVirtualDJBeatgrid() => ReadBeatgridSettings().Enabled;
    public string BeatgridSource() => ReadBeatgridSettings().Source;

    public void SetVirtualDJBeatgrid(bool enabled) =>
        SetBeatgridSettings(enabled, BeatgridSource());

    public void SetBeatgridSettings(bool enabled, string source)
    {
        if (source is not ("virtualdj" or "mixxx" or "djay")) throw new ArgumentException("Invalid beatgrid source.", nameof(source));
        Files.WriteAtomic(BeatgridSettingsFile, JsonSerializer.SerializeToUtf8Bytes(
            new { lighting = enabled ? "virtualdj" : "amadeus", source }));
    }
}
