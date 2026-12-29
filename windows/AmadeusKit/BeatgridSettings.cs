using System.Text.Json;

namespace AmadeusKit;

public sealed partial record Workspace
{
    string BeatgridSettingsFile => Path.Combine(Data, "config", "beatgrid.json");

    public bool UseVirtualDJBeatgrid()
    {
        byte[] bytes;
        try { bytes = File.ReadAllBytes(BeatgridSettingsFile); }
        catch (FileNotFoundException) { return true; }
        catch (DirectoryNotFoundException) { return true; }
        using var document = JsonDocument.Parse(bytes);
        if (document.RootElement.ValueKind != JsonValueKind.Object
            || !document.RootElement.TryGetProperty("lighting", out var value) || value.ValueKind != JsonValueKind.String)
            throw new JsonException("Invalid beatgrid setting.");
        return value.GetString() switch
        {
            "virtualdj" => true,
            "amadeus" => false,
            _ => throw new JsonException("Invalid beatgrid setting."),
        };
    }

    public void SetVirtualDJBeatgrid(bool enabled) =>
        Files.WriteAtomic(BeatgridSettingsFile, JsonSerializer.SerializeToUtf8Bytes(
            new { lighting = enabled ? "virtualdj" : "amadeus" }));
}
