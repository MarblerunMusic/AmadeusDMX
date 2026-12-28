// Small formatting helpers shared by the views.
using static AmadeusKit.Strings;

namespace AmadeusDMX;

public static class Formatting
{
    /// 83.4 s → "1:23"
    public static string TimeString(double t)
    {
        var s = Math.Max(0, (int)t);
        return $"{s / 60}:{s % 60:00}";
    }

    /// 0.7 → "70%"
    public static string Percent(double v) => $"{(int)Math.Round(v * 100, MidpointRounding.AwayFromZero)}%";

    /// "drop" → "Drop" (Swift's `.capitalized` for one word).
    public static string Capitalized(string s) =>
        string.Join(' ', s.Split(' ').Select(w => w.Length == 0 ? w : char.ToUpperInvariant(w[0]) + w[1..].ToLowerInvariant()));

    public static string SongPreparationStage(SongAnalysisItem item) => item.Progress switch
    {
        { Stage: "audio_scan", Percent: { } p } => L("Reading audio for analysis: {0}%", p),
        { Stage: "audio_finishing" } => L("Finishing audio analysis…"),
        { Stage: "instruments", Percent: { } p } => L("Separating instruments: ~{0}%", p),
        { Stage: "instruments_finishing" } => L("Saving separated instruments…"),
        { Stage: "instruments_restart" } => L("Restarting separation on the processor…"),
        _ when item.Kind == SongPreparationKind.Audio => L("Loading audio for analysis…"),
        _ when item.Kind == SongPreparationKind.Instruments => L("Loading instrument separation…"),
        _ => L("Downloading the instrument model…"),
    };
}
