namespace AmadeusKit;

public sealed record SongFormState(SongPreviewSection[] Sections, SongEditInterval[] Edits, SongDisplayLabel[] Labels)
{
    public SongFormState(SongPreviewSection[] sections, SongEditInterval[] edits) : this(sections, edits, []) { }
}

public static class SongFormEditor
{
    const double MinLength = 0.1;
    const double Tolerance = 1e-6;

    public static bool SameEdits(SongFormState first, SongFormState second) =>
        first.Edits.SequenceEqual(second.Edits) && first.Labels.SequenceEqual(second.Labels);

    public static bool CanRebase(SongFormState before, SongFormState after, SongFormState confirmed)
    {
        if (!before.Edits.SequenceEqual(confirmed.Edits) || !before.Labels.SequenceEqual(confirmed.Labels)
            || before.Sections.Length != confirmed.Sections.Length) return false;
        for (var i = 0; i < before.Sections.Length; i++)
        {
            var old = before.Sections[i];
            var actual = confirmed.Sections[i];
            if (old.Start != actual.Start || old.End != actual.End || old.Manual != actual.Manual
                || old.Label != actual.Label) return false;
            if (old.Name == actual.Name) continue;
            if (old.Manual) return false;
            var cuts = before.Edits.Concat(after.Edits).SelectMany(s => new[] { s.Start, s.End })
                .Where(t => t > old.Start && t < old.End).Append(old.Start).Append(old.End).Distinct().Order().ToArray();
            for (var j = 0; j + 1 < cuts.Length; j++)
            {
                var middle = (cuts[j] + cuts[j + 1]) / 2;
                var previous = before.Edits.FirstOrDefault(s => s.Start <= middle && middle < s.End)?.Name;
                var next = after.Edits.FirstOrDefault(s => s.Start <= middle && middle < s.End)?.Name;
                if (previous != next) return false;
            }
        }
        return true;
    }

    public static double? NearestBeat(double[] beats, double time, double start, double end)
    {
        double? nearest = null;
        var distance = double.PositiveInfinity;
        foreach (var beat in beats)
        {
            if (beat < start - Tolerance || beat > end + Tolerance) continue;
            var delta = Math.Abs(beat - time);
            if (delta < distance) { distance = delta; nearest = beat; }
        }
        return nearest;
    }

    public static double SnapOrFree(double[] beats, double time, double start, double end)
    {
        if (beats.Length > 0 && time >= beats[0] && time <= beats[^1]
            && NearestBeat(beats, time, start, end) is { } beat) return beat;
        return Math.Clamp(time, start, end);
    }

    public static SongFormState Label(SongFormState state, SongPreviewSection[] automatic, double duration,
        int[] selected, string?[] names)
    {
        if (selected.Length == 0 || selected.Length != names.Length) throw new InvalidOperationException("Select sections.");
        var edits = state.Edits;
        for (var i = 0; i < selected.Length; i++)
        {
            var section = state.Sections[selected[i]];
            var start = Math.Max(0, section.Start);
            var end = Math.Min(duration, section.End);
            var replacement = names[i] is { } name ? new[] { new SongEditInterval(start, end, name) } : [];
            edits = Replace(edits, start, end, replacement);
        }
        return State(automatic, edits, duration, state.Labels);
    }

    /// Cuts each selected section at <paramref name="at"/> (snapped to a beat), or in half.
    public static SongFormState Split(SongFormState state, SongPreviewSection[] automatic, double duration,
        double[] beats, int[] selected, double? at = null)
    {
        if (selected.Length == 0) throw new InvalidOperationException("Select sections.");
        var edits = state.Edits;
        var labels = state.Labels;
        foreach (var index in selected)
        {
            var section = state.Sections[index];
            var start = Math.Max(0, section.Start);
            var end = Math.Min(duration, section.End);
            if (string.IsNullOrEmpty(section.Name)) throw new InvalidOperationException("Choose a section type first.");
            if (end - start < 2 * MinLength) throw new InvalidOperationException("A section must be at least 0.1 seconds long.");
            var middle = SnapOrFree(beats, at ?? (start + end) / 2, start + MinLength, end - MinLength);
            edits = Replace(edits, start, end,
                [new SongEditInterval(start, middle, section.Name), new SongEditInterval(middle, end, section.Name)]);
            labels = ReplaceLabels(labels, start, end, section.Label is { } text
                ? [new SongDisplayLabel(start, middle, text), new SongDisplayLabel(middle, end, text)] : []);
        }
        return State(automatic, edits, duration, labels);
    }

    public static SongFormState Merge(SongFormState state, SongPreviewSection[] automatic, double duration, int[] selected)
    {
        if (selected.Length < 2) throw new InvalidOperationException("Select at least two adjacent sections.");
        Array.Sort(selected);
        for (var i = 1; i < selected.Length; i++)
            if (selected[i] != selected[i - 1] + 1
                || Math.Abs(state.Sections[selected[i - 1]].End - state.Sections[selected[i]].Start) > Tolerance)
                throw new InvalidOperationException("Select adjacent sections to merge.");
        var first = state.Sections[selected[0]];
        var last = state.Sections[selected[^1]];
        if (string.IsNullOrEmpty(first.Name)) throw new InvalidOperationException("Choose a section type first.");
        var start = Math.Max(0, first.Start);
        var end = Math.Min(duration, last.End);
        var labels = ReplaceLabels(state.Labels, start, end, first.Label is { } text
            ? [new SongDisplayLabel(start, end, text)] : []);
        return State(automatic, Replace(state.Edits, start, end, [new SongEditInterval(start, end, first.Name)]), duration, labels);
    }

    public static SongFormState Move(SongFormState state, SongPreviewSection[] automatic, double duration,
        int leftIndex, double position)
    {
        var left = state.Sections[leftIndex];
        var right = state.Sections[leftIndex + 1];
        var start = Math.Max(0, left.Start);
        var end = Math.Min(duration, right.End);
        if (Math.Abs(left.End - right.Start) > Tolerance) throw new InvalidOperationException("Sections are not adjacent.");
        if (string.IsNullOrEmpty(left.Name) || string.IsNullOrEmpty(right.Name))
            throw new InvalidOperationException("Choose section types before moving this boundary.");
        SongEditInterval[] replacement;
        SongDisplayLabel[] replacementLabels;
        if (position <= start + Tolerance)
        {
            replacement = [new SongEditInterval(start, end, right.Name)];
            replacementLabels = right.Label is { } text ? [new SongDisplayLabel(start, end, text)] : [];
        }
        else if (position >= end - Tolerance)
        {
            replacement = [new SongEditInterval(start, end, left.Name)];
            replacementLabels = left.Label is { } text ? [new SongDisplayLabel(start, end, text)] : [];
        }
        else if (position - start < MinLength || end - position < MinLength)
            throw new InvalidOperationException("A section must be at least 0.1 seconds long.");
        else
        {
            replacement = [new SongEditInterval(start, position, left.Name), new SongEditInterval(position, end, right.Name)];
            var names = new List<SongDisplayLabel>();
            if (left.Label is { } leftText) names.Add(new SongDisplayLabel(start, position, leftText));
            if (right.Label is { } rightText) names.Add(new SongDisplayLabel(position, end, rightText));
            replacementLabels = names.ToArray();
        }
        return State(automatic, Replace(state.Edits, start, end, replacement), duration,
            ReplaceLabels(state.Labels, start, end, replacementLabels));
    }

    public static SongFormState Rename(SongFormState state, SongPreviewSection[] automatic, double duration,
        int[] selected, string? name)
    {
        if (selected.Length == 0) throw new InvalidOperationException("Select sections.");
        var labels = state.Labels;
        foreach (var index in selected)
        {
            var section = state.Sections[index];
            var start = Math.Max(0, section.Start);
            var end = Math.Min(duration, section.End);
            labels = ReplaceLabels(labels, start, end, name is null ? [] : [new SongDisplayLabel(start, end, name)]);
        }
        return State(automatic, state.Edits, duration, labels);
    }

    static SongEditInterval[] Replace(SongEditInterval[] edits, double start, double end, SongEditInterval[] replacement)
    {
        var result = new List<SongEditInterval>();
        foreach (var section in edits)
        {
            if (section.End <= start || section.Start >= end) { result.Add(section); continue; }
            if (section.Start < start) result.Add(section with { End = start });
            if (section.End > end) result.Add(section with { Start = end });
        }
        result.AddRange(replacement);
        return result.OrderBy(section => section.Start).ToArray();
    }

    static SongDisplayLabel[] ReplaceLabels(SongDisplayLabel[] labels, double start, double end,
        SongDisplayLabel[] replacement)
    {
        var result = new List<SongDisplayLabel>();
        foreach (var label in labels)
        {
            if (label.End <= start || label.Start >= end) { result.Add(label); continue; }
            if (label.Start < start) result.Add(label with { End = start });
            if (label.End > end) result.Add(label with { Start = end });
        }
        result.AddRange(replacement);
        return result.OrderBy(label => label.Start).ToArray();
    }

    public static SongFormState State(SongPreviewSection[] automatic, SongEditInterval[] edits, double duration,
        SongDisplayLabel[]? labels = null)
    {
        var rows = new List<SongPreviewSection>();
        for (var i = 0; i < automatic.Length; i++)
        {
            var source = automatic[i];
            var start = i == 0 && edits.Any(e => e.Start < source.Start) ? 0 : source.Start;
            var end = i == automatic.Length - 1 && edits.Any(e => e.End > source.End) ? duration : source.End;
            var cuts = edits.SelectMany(e => new[] { e.Start, e.End })
                .Where(t => t > start && t < end).Append(start).Append(end).Distinct().Order().ToArray();
            for (var j = 0; j + 1 < cuts.Length; j++)
            {
                var a = cuts[j];
                var b = cuts[j + 1];
                var edit = edits.FirstOrDefault(e => e.Start <= a && b <= e.End);
                var row = new SongPreviewSection(a, b, edit?.Name ?? source.Name, edit is not null);
                if (edit is not null && rows.Count > 0 && rows[^1].End == a
                    && rows[^1].Manual && rows[^1].Start >= edit.Start)
                    rows[^1] = rows[^1] with { End = b };
                else rows.Add(row);
            }
        }
        labels ??= [];
        var displayed = new List<SongPreviewSection>();
        foreach (var row in rows)
        {
            var cuts = labels.SelectMany(label => new[] { label.Start, label.End })
                .Where(t => t > row.Start && t < row.End).Append(row.Start).Append(row.End).Distinct().Order().ToArray();
            for (var i = 0; i + 1 < cuts.Length; i++)
            {
                var start = cuts[i];
                var end = cuts[i + 1];
                var label = labels.FirstOrDefault(item => item.Start <= start && end <= item.End);
                displayed.Add(row with { Start = start, End = end, Label = label?.Text });
            }
        }
        return new SongFormState(displayed.ToArray(), edits, labels);
    }
}
