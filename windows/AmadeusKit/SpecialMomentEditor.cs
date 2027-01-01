using static AmadeusKit.Strings;

namespace AmadeusKit;

public static class SpecialMomentEditor
{
    public const int MaximumMoments = 256;
    public static readonly string[] Kinds = ["hit", "prechorus_drop", "final_hit_fade", "hard_transition"];

    public static bool Same(IReadOnlyList<SongSpecialMoment> first, IReadOnlyList<SongSpecialMoment> second) =>
        first.SequenceEqual(second);

    public static (double Start, double End) Bounds(SongSpecialMoment moment) =>
        (moment.Kind == "hit" ? moment.LeadStart ?? moment.Time : moment.Time,
         moment.Kind == "prechorus_drop" ? moment.Release ?? moment.Time + moment.Duration
             : moment.Time + moment.Duration);

    public static string Select(IReadOnlyList<SongSpecialMoment> moments, ISet<string> selected,
        string? anchor, string id, bool shift, bool control)
    {
        var index = -1;
        var first = -1;
        for (var i = 0; i < moments.Count; i++)
        {
            if (moments[i].Id == id) index = i;
            if (moments[i].Id == anchor) first = i;
        }
        if (index < 0) throw new InvalidOperationException(L("The selected special moment changed."));
        if (shift && first >= 0)
        {
            if (!control) selected.Clear();
            for (var i = Math.Min(first, index); i <= Math.Max(first, index); i++) selected.Add(moments[i].Id);
            return moments[first].Id;
        }
        if (control)
        {
            if (!selected.Add(id)) selected.Remove(id);
        }
        else
        {
            selected.Clear();
            selected.Add(id);
        }
        return id;
    }

    public static double HitLeadStart(double time, double[] beats)
    {
        if (beats.Length < 2) return Math.Max(0, time - 1);
        var index = Array.BinarySearch(beats, time);
        if (index < 0) index = ~index - 1;
        var firstStep = beats[1] - beats[0];
        var lastStep = beats[^1] - beats[^2];
        var position = index < 0 ? (time - beats[0]) / firstStep
            : index >= beats.Length - 1 ? beats.Length - 1 + (time - beats[^1]) / lastStep
            : index + (time - beats[index]) / (beats[index + 1] - beats[index]);
        var lead = position - 2;
        if (lead <= 0) return Math.Max(0, beats[0] + lead * firstStep);
        if (lead >= beats.Length - 1) return Math.Max(0, beats[^1] + (lead - beats.Length + 1) * lastStep);
        var left = (int)lead;
        return Math.Max(0, beats[left] + (lead - left) * (beats[left + 1] - beats[left]));
    }

    public static SongSpecialMoment[] Add(IReadOnlyList<SongSpecialMoment> moments, string kind, double time,
        double duration, SongPreviewSection[] sections, double songDuration, double? release = null, double[]? beats = null)
    {
        if (moments.Count >= MaximumMoments) throw new InvalidOperationException(L("Too many special moments."));
        var next = moments.Append(new SongSpecialMoment(Guid.NewGuid().ToString(), kind, time, duration,
                kind == "prechorus_drop" ? release ?? time + duration : null,
                kind == "hit" ? HitLeadStart(time, beats ?? []) : null, kind == "hit" ? 0.3 : null))
            .OrderBy(moment => moment.Time).ToArray();
        Validate(next, sections, songDuration);
        return next;
    }

    public static SongSpecialMoment[] Update(IReadOnlyList<SongSpecialMoment> moments, string id, string kind,
        double time, double duration, SongPreviewSection[] sections, double songDuration, double? release = null,
        double? leadStart = null, double? leadLevel = null)
    {
        if (!Guid.TryParse(id, out _)) throw new InvalidOperationException(L("Invalid special-moment ID."));
        var found = false;
        var next = moments.Select(moment =>
        {
            if (moment.Id != id) return moment;
            found = true;
            return moment with { Kind = kind, Time = time, Duration = duration,
                Release = kind == "prechorus_drop" ? release ?? moment.Release ?? time + duration : null,
                LeadStart = kind == "hit" ? leadStart ?? (moment.Kind == "hit" ? moment.LeadStart : HitLeadStart(time, [])) : null,
                LeadLevel = kind == "hit" ? leadLevel ?? (moment.Kind == "hit" ? moment.LeadLevel : 0.3) : null };
        }).OrderBy(moment => moment.Time).ToArray();
        if (!found) throw new InvalidOperationException(L("The selected special moment changed."));
        Validate(next, sections, songDuration);
        return next;
    }

    public static SongSpecialMoment[] Move(IReadOnlyList<SongSpecialMoment> moments, string id, double time,
        double[] beats, SongPreviewSection[] sections, double songDuration, string handle = "start")
    {
        var item = moments.FirstOrDefault(moment => moment.Id == id)
            ?? throw new InvalidOperationException(L("The selected special moment changed."));
        var nearest = item.Kind switch
        {
            "hard_transition" => sections.Skip(1).Select(section => section.Start),
            _ => null,
        };
        if (nearest is not null)
            time = nearest.OrderBy(candidate => Math.Abs(candidate - time)).FirstOrDefault(double.NaN);
        else if (item.Kind == "hit" && handle == "end")
            time = Math.Clamp(time, 0, songDuration);
        else if (beats.Length > 0 && time >= beats[0] && time <= beats[^1]
                 && SongFormEditor.NearestBeat(beats, time, 0, songDuration) is { } beat)
            time = beat;
        else time = Math.Clamp(time, 0, songDuration);
        if (item.Kind == "prechorus_drop")
        {
            var end = item.Time + item.Duration;
            var release = item.Release ?? end;
            var start = item.Time;
            if (handle == "start") start = Math.Clamp(time, 0, end - 0.25);
            else if (handle == "end") end = Math.Clamp(time, start + 0.25, release);
            else if (handle == "release") release = Math.Clamp(time, end, songDuration);
            else throw new InvalidOperationException(L("Invalid special moment."));
            return Update(moments, id, item.Kind, start, end - start, sections, songDuration, release);
        }
        if (item.Kind == "final_hit_fade")
        {
            if (sections.Length == 0) throw new InvalidOperationException(L("The final section is unavailable."));
            if (sections[^1].Start > songDuration - 0.25)
                throw new InvalidOperationException(L("Special-moment duration is outside its allowed range."));
            time = Math.Clamp(time, Math.Max(sections[^1].Start, songDuration - 30), songDuration - 0.25);
        }
        else if (item.Kind == "hit")
        {
            if (handle == "lead")
                return Update(moments, id, item.Kind, item.Time, item.Duration, sections, songDuration,
                    leadStart: Math.Clamp(time, 0, item.Time), leadLevel: item.LeadLevel ?? 0.3);
            if (handle == "end")
            {
                if (songDuration - item.Time < 0.05)
                    throw new InvalidOperationException(L("A hit cannot continue past the end of the song."));
                return Update(moments, id, item.Kind, item.Time,
                    Math.Clamp(time - item.Time, 0.05, Math.Min(2, songDuration - item.Time)),
                    sections, songDuration, leadStart: item.LeadStart, leadLevel: item.LeadLevel);
            }
            if (handle != "start") throw new InvalidOperationException(L("Invalid special moment."));
            if (item.LeadStart is double lead && lead > songDuration - item.Duration)
                throw new InvalidOperationException(L("A hit cannot continue past the end of the song."));
            time = Math.Clamp(time, item.LeadStart ?? 0, songDuration - item.Duration);
        }
        var length = item.Kind == "final_hit_fade" ? songDuration - time : item.Duration;
        return Update(moments, id, item.Kind, time, length, sections, songDuration);
    }

    public static SongSpecialMoment[] Delete(IReadOnlyList<SongSpecialMoment> moments, string id)
    {
        if (!moments.Any(moment => moment.Id == id))
            throw new InvalidOperationException(L("The selected special moment changed."));
        return moments.Where(moment => moment.Id != id).ToArray();
    }

    public static SongSpecialMoment[] Delete(IReadOnlyList<SongSpecialMoment> moments, IReadOnlySet<string> ids)
    {
        if (ids.Count == 0 || ids.Any(id => !moments.Any(moment => moment.Id == id)))
            throw new InvalidOperationException(L("The selected special moment changed."));
        return moments.Where(moment => !ids.Contains(moment.Id)).ToArray();
    }

    public static (SongSpecialMoment[] Moments, string[] AddedIds) Paste(
        IReadOnlyList<SongSpecialMoment> moments, IReadOnlyList<SongSpecialMoment> clipboard, double position,
        SongPreviewSection[] sections, double songDuration)
    {
        if (clipboard.Count == 0 || !double.IsFinite(position) || position < 0 || position > songDuration)
            throw new InvalidOperationException(L("Invalid special-moment paste position."));
        if (moments.Count + clipboard.Count > MaximumMoments)
            throw new InvalidOperationException(L("Too many special moments."));
        var first = clipboard.Min(moment => Bounds(moment).Start);
        var shift = position - first;
        var transition = clipboard.FirstOrDefault(moment => moment.Kind == "hard_transition");
        if (transition is not null)
        {
            var nearest = sections.Skip(1).Select(section => section.Start)
                .OrderBy(time => Math.Abs(time - transition.Time - shift)).FirstOrDefault(double.NaN);
            if (!double.IsFinite(nearest))
                throw new InvalidOperationException(L("A hard transition must sit on a song-section boundary."));
            shift = nearest - transition.Time;
        }
        var copies = clipboard.Select(moment =>
        {
            var time = moment.Time + shift;
            return moment with
            {
                Id = Guid.NewGuid().ToString(),
                Time = time,
                Duration = moment.Kind == "final_hit_fade" ? songDuration - time : moment.Duration,
                Release = moment.Release is double release ? release + shift : null,
                LeadStart = moment.LeadStart is double lead ? lead + shift : null,
            };
        }).ToArray();
        var next = moments.Concat(copies).OrderBy(moment => moment.Time).ToArray();
        Validate(next, sections, songDuration);
        return (next, copies.Select(moment => moment.Id).ToArray());
    }

    public static void Validate(IReadOnlyList<SongSpecialMoment> moments, SongPreviewSection[] sections,
        double songDuration)
    {
        if (moments.Count > MaximumMoments || !double.IsFinite(songDuration) || songDuration <= 0)
            throw new InvalidOperationException(L("Invalid special-moment timeline."));
        if (moments.Select(moment => moment.Id).Distinct().Count() != moments.Count)
            throw new InvalidOperationException(L("Special moments need unique IDs."));
        foreach (var moment in moments)
        {
            if (!Guid.TryParse(moment.Id, out _) || !Kinds.Contains(moment.Kind)
                || !double.IsFinite(moment.Time) || !double.IsFinite(moment.Duration)
                || moment.Time < 0 || moment.Time >= songDuration)
                throw new InvalidOperationException(L("Invalid special moment."));
            var min = moment.Kind switch { "hard_transition" => 0.0, "hit" => 0.05, _ => 0.25 };
            var max = moment.Kind switch
            {
                "hit" => 2.0, "prechorus_drop" => songDuration, "final_hit_fade" => 30.0, _ => 0.0,
            };
            if (moment.Duration < min || moment.Duration > max)
                throw new InvalidOperationException(L("Special-moment duration is outside its allowed range."));
            if (moment.Kind == "hard_transition" && !sections.Skip(1).Any(section => Near(section.Start, moment.Time)))
                throw new InvalidOperationException(L("A hard transition must sit on a song-section boundary."));
            if (moment.Kind == "prechorus_drop")
            {
                if (moment.Release is not double release || !double.IsFinite(release)
                    || moment.Time + moment.Duration > release + 0.001 || release > songDuration)
                    throw new InvalidOperationException(L("The fade start, fade end and release must be in order within the song."));
            }
            if (moment.Kind == "final_hit_fade"
                && (Math.Abs(moment.Time + moment.Duration - songDuration) > 0.001
                    || sections.Length == 0 || moment.Time < sections[^1].Start - 0.001))
                throw new InvalidOperationException(L("The final hit and fade must finish at the end of the song."));
            if (moment.Kind == "hit" && moment.Time + moment.Duration > songDuration + 0.001)
                throw new InvalidOperationException(L("A hit cannot continue past the end of the song."));
            if (moment.Kind == "hit")
            {
                if (moment.LeadStart is double lead && (!double.IsFinite(lead) || lead < 0 || lead > moment.Time))
                    throw new InvalidOperationException(L("The hit lead-up must start between the beginning of the song and the hit."));
                if (moment.LeadLevel is double level && (!double.IsFinite(level) || level < 0 || level > 1))
                    throw new InvalidOperationException(L("The hit lead-up level must be between 0 and 1."));
            }
            else if (moment.LeadStart is not null || moment.LeadLevel is not null)
                throw new InvalidOperationException(L("Only a hit can have a lead-up."));
        }
    }

    static bool Near(double a, double b) => Math.Abs(a - b) <= 0.001;
}
