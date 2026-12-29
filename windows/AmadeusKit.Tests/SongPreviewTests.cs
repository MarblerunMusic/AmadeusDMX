using System.Text.Json;
using System.Diagnostics;

namespace AmadeusKit.Tests;

public sealed class SongPreviewTests
{
    [Fact]
    public void PlayheadFollowKeepsTheTwentyPercentAnchorAndClampsToBothEnds()
    {
        var follow = new SongTimelineFollow();
        Assert.Equal(0, follow.Offset(0.01, 1000, 200, true));
        Assert.Equal(0, follow.Offset(0.04, 1000, 200, true));
        Assert.Equal(260, follow.Offset(0.3, 1000, 200, true));
        Assert.Equal(800, follow.Offset(0.95, 1000, 200, true));
        Assert.Equal(0, follow.Offset(0.5, 200, 200, true));
        Assert.Null(follow.Offset(0.3, 1000, 200, false));
        Assert.Equal(260, follow.Offset(0.3, 1000, 200, false, requested: true));
    }

    [Fact]
    public void ManualPanAndSongEndDoNotMoveTheViewUntilFollowingCanResume()
    {
        var follow = new SongTimelineFollow();
        follow.SetEnabled(false);
        Assert.Null(follow.Offset(0.5, 1000, 200, true));
        follow.PlaybackEnded();
        follow.PlaybackStarted();
        Assert.Null(follow.Offset(0.5, 1000, 200, true));
        follow.SetEnabled(true);
        follow.PlaybackEnded();
        Assert.Null(follow.Offset(0, 1000, 200, false, requested: true));
        follow.PlaybackStarted();
        Assert.Equal(0, follow.Offset(0, 1000, 200, true));
        follow.PlaybackEnded();
        follow.Seeked();
        Assert.Equal(460, follow.Offset(0.5, 1000, 200, false, requested: true));
    }

    [Fact]
    public void DirtyStateTracksSavedSectionAndDisplayNameChanges()
    {
        SongPreviewSection[] original = [new(0, 4, "intro", false)];
        var saved = new SongFormState(original, []);
        var changed = SongFormEditor.Label(saved, original, 4, [0], ["verse"]);
        var renamed = SongFormEditor.Rename(saved, original, 4, [0], "Opening");
        Assert.True(SongFormEditor.SameEdits(saved, new SongFormState(original, [])));
        Assert.False(SongFormEditor.SameEdits(saved, changed));
        Assert.False(SongFormEditor.SameEdits(saved, renamed));
        Assert.True(SongFormEditor.SameEdits(saved, SongFormEditor.Rename(renamed, original, 4, [0], null)));
    }

    [Fact]
    public void EverySongSectionHasADistinctColor()
    {
        string[] names = ["intro", "verse", "verse2", "prechorus", "chorus", "bridge", "middle", "instrumental", "instrumental2",
            "drop", "outro", "groove", "buildup", "breakdown"];
        for (var i = 0; i < names.Length; i++)
            for (var j = i + 1; j < names.Length; j++)
                Assert.True(System.Numerics.Vector3.Distance(Sections.SongColor(names[i]), Sections.SongColor(names[j])) >= 0.2f,
                    $"{names[i]} and {names[j]} are too similar");
    }

    [Fact]
    public void NewDirectorSectionsUseTheirEditorColors()
    {
        foreach (var section in new[] { "prechorus", "instrumental" })
        {
            Assert.Contains(section, Sections.Order);
            Assert.Equal(Sections.SongColor(section), Sections.Color(section));
        }
    }

    [Fact]
    public void GenreEstimatesDistinguishUnknownMissingAndErrors()
    {
        string Response(string state, string? estimate = null, string? error = null) =>
            JsonSerializer.Serialize(new
            {
                content = new string('a', 64), identity = new string('b', 64), choice = (string?)null, source = "auto",
                genres = new[] { "rock", "pop" }, estimate, estimate_state = state, estimate_error = error,
            });
        Assert.Equal("rock", SongGenre.Parse(Response("detected", "rock")).Estimate);
        Assert.Equal("unknown", SongGenre.Parse(Response("unknown")).EstimateState);
        Assert.Equal("missing", SongGenre.Parse(Response("missing")).EstimateState);
        Assert.Equal("bad cache", SongGenre.Parse(Response("error", error: "bad cache")).EstimateError);
        Assert.Throws<JsonException>(() => SongGenre.Parse(Response("detected")));
        Assert.Throws<JsonException>(() => SongGenre.Parse(Response("unknown", "rock")));
        Assert.Throws<JsonException>(() => SongGenre.Parse(Response("error")));
        Assert.Throws<JsonException>(() => SongGenre.Parse(Response("unknown").Replace(new string('b', 64), "bad")));
    }

    [Fact]
    public async Task GenreBatchStreamsResultsAndReportsInvalidOrIncompleteOutput()
    {
        var snapshot = new SongGenreSnapshot(new string('a', 64), null, "auto", ["rock"],
            "rock", "detected", null, new string('b', 64));
        var first = JsonSerializer.Serialize(new SongGenreResult("first", snapshot, null));
        var second = JsonSerializer.Serialize(new SongGenreResult("second", null, "file unavailable"));
        var received = new List<SongGenreResult>();
        await SongGenre.ReadBatchResults(new StringReader(first + "\n" + second + "\n"), ["first", "second"],
            received.Add, CancellationToken.None);
        Assert.Equal("rock", received[0].Snapshot?.Estimate);
        Assert.Equal("file unavailable", received[1].Error);
        await Assert.ThrowsAsync<JsonException>(() => SongGenre.ReadBatchResults(
            new StringReader(first), ["first", "second"], _ => { }, CancellationToken.None));
        await Assert.ThrowsAsync<JsonException>(() => SongGenre.ReadBatchResults(
            new StringReader(second), ["first"], _ => { }, CancellationToken.None));
        var invalid = JsonSerializer.Serialize(new SongGenreResult("first", snapshot, "unexpected error"));
        await Assert.ThrowsAsync<JsonException>(() => SongGenre.ReadBatchResults(
            new StringReader(invalid), ["first"], _ => Assert.Fail("Invalid results must not be delivered."),
            CancellationToken.None));
        using var cancellation = new CancellationTokenSource();
        await Assert.ThrowsAnyAsync<OperationCanceledException>(() => SongGenre.ReadBatchResults(
            new StringReader(first + "\n" + second), ["first", "second"], _ => cancellation.Cancel(),
            cancellation.Token));
    }

    [Fact]
    public void ReadsAValidPreviewAndRejectsBrokenWaveformsAndSections()
    {
        var source = Path.GetFullPath("song.wav");
        string Preview(double duration, float[] peaks, object[] sections) => JsonSerializer.Serialize(new
        {
            source, duration, peaks, sections, automatic = sections, beats = Array.Empty<double>(),
            bars = Array.Empty<int>(), form = "ready", error = (string?)null,
            snapshot = new { content = new string('a', 64), location = new string('b', 64), duration = 2, saved = (object?)null },
        });
        var valid = Preview(2, [0, 0.5f, 1], [new { start = 0.1, end = 1.5, name = "verse", manual = true }]);
        var data = SongPreview.Parse(valid);
        Assert.Equal(source, data.Source);
        Assert.Equal("missing", data.GridStatus);
        Assert.True(data.Sections[0].Manual);
        Assert.Equal("virtualdj_fluid", SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"virtualdj_fluid\",\"source\":")).GridStatus);
        Assert.Throws<JsonException>(() => SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"invalid-source\",\"source\":")));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(0, [0.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [1.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [0.5f],
            [new { start = 1.0, end = 0.5, name = "verse", manual = true }])));
    }

    [Fact]
    public void SectionRequestKeepsTheWorkerSnapshotAndSelectedTimes()
    {
        var saved = new SongLoadedEdits(new SongSavedEdits(12, [new SongEditInterval(1, 4, "verse")]), "copy");
        var snapshot = new SongEditSnapshot(new string('a', 64), new string('b', 64), 12, saved);
        var selected = new SongPreviewSection(1, 4, "verse", true);
        using var request = JsonDocument.Parse(JsonSerializer.Serialize(new { snapshot, selected, name = (string?)null }));
        var root = request.RootElement;
        Assert.Equal("copy", root.GetProperty("snapshot").GetProperty("saved").GetProperty("scope").GetString());
        Assert.Equal(1, root.GetProperty("selected").GetProperty("start").GetDouble());
        Assert.True(root.GetProperty("selected").GetProperty("manual").GetBoolean());
        Assert.Equal(JsonValueKind.Null, root.GetProperty("name").ValueKind);
    }

    [Fact]
    public void EditsMultipleSectionsAndResetsToOriginalForm()
    {
        SongPreviewSection[] original =
        [
            new(0, 4, "intro", false), new(4, 8, "verse", false), new(8, 12, "chorus", false),
        ];
        var state = new SongFormState(original, []);
        var split = SongFormEditor.Split(state, original, 12, [0, 1, 3, 4, 5, 6, 7, 8, 12], [0, 1]);
        Assert.Equal(new[] { 0d, 1, 4, 6, 8 }, split.Sections.Select(s => s.Start));
        Assert.All(split.Sections.Take(4), s => Assert.True(s.Manual));
        var merged = SongFormEditor.Merge(split, original, 12, [0, 1, 2]);
        Assert.Equal(new SongPreviewSection(0, 6, "intro", true), merged.Sections[0]);
        var reset = SongFormEditor.Label(merged, original, 12, [0], [null]);
        Assert.Equal(new SongPreviewSection(0, 4, "intro", false), reset.Sections[0]);
        Assert.Equal(new SongPreviewSection(4, 6, "verse", false), reset.Sections[1]);
        Assert.Equal(new SongPreviewSection(6, 8, "verse", true), reset.Sections[2]);
    }

    [Fact]
    public void DraggingToEitherOuterBoundaryRemovesTheCoveredSection()
    {
        SongPreviewSection[] original =
        [
            new(0, 4, "intro", false), new(4, 8, "verse", false), new(8, 12, "chorus", false),
        ];
        var state = new SongFormState(original, []);
        var rightDeleted = SongFormEditor.Move(state, original, 12, 0, 8);
        Assert.Equal(new SongPreviewSection(0, 8, "intro", true), rightDeleted.Sections[0]);
        Assert.Equal(original[2], rightDeleted.Sections[1]);
        var leftDeleted = SongFormEditor.Move(state, original, 12, 0, 0);
        Assert.Equal(new SongPreviewSection(0, 8, "verse", true), leftDeleted.Sections[0]);
        Assert.Equal(3, SongFormEditor.NearestBeat([1, 3, 4], 2.8, 0.1, 3.9));
        Assert.Null(SongFormEditor.NearestBeat([1, 4], 2, 1.1, 3.9));
    }

    [Fact]
    public void SectionsCanBeSplitAndMovedOutsideTheBeatgrid()
    {
        SongPreviewSection[] original = [new(0, 10, "intro", false)];
        var state = new SongFormState(original, []);
        var split = SongFormEditor.Split(state, original, 10, [8, 9], [0]);
        Assert.Equal(5, split.Sections[0].End);
        Assert.Equal(2, SongFormEditor.SnapOrFree([8, 9], 2, 0.1, 9.9));
        Assert.Equal(9, SongFormEditor.SnapOrFree([8, 9], 8.6, 0.1, 9.9));
        Assert.Equal(9.5, SongFormEditor.SnapOrFree([8, 9], 9.5, 0.1, 9.9));
        Assert.Equal(3, SongFormEditor.SnapOrFree([], 3, 0.1, 9.9));
        Assert.Equal(8.5, SongFormEditor.SnapOrFree([8, 9], 8.5, 8.2, 8.8));
        var moved = SongFormEditor.Move(split, original, 10, 0, 2);
        Assert.Equal(2, moved.Sections[0].End);
        var noBeats = SongFormEditor.Split(state, original, 10, [], [0]);
        Assert.Equal(5, noBeats.Sections[0].End);
        SongPreviewSection[] shortSection = [new(0, 0.19, "intro", false)];
        Assert.Throws<InvalidOperationException>(() =>
            SongFormEditor.Split(new SongFormState(shortSection, []), shortSection, 0.19, [], [0]));
    }

    [Fact]
    public void SplittingAtAChosenTimeSnapsToTheNearestBeatThere()
    {
        SongPreviewSection[] original = [new(0, 10, "verse", false)];
        var state = new SongFormState(original, []);
        double[] beats = [0, 2, 4, 6, 8, 10];
        Assert.Equal(8, SongFormEditor.Split(state, original, 10, beats, [0], 7.4).Sections[0].End);
        Assert.Equal(7.4, SongFormEditor.Split(state, original, 10, [], [0], 7.4).Sections[0].End);
        Assert.Equal(2, SongFormEditor.Split(state, original, 10, beats, [0], 0).Sections[0].End);
    }

    [Fact]
    public void CustomNamesFollowEditsWithoutChangingSectionTypes()
    {
        SongPreviewSection[] original = [new(0, 4, "intro", false), new(4, 8, "verse", false)];
        var state = SongFormEditor.Rename(new SongFormState(original, []), original, 8, [0], "Opening");
        Assert.Equal("Opening", state.Sections[0].Label);
        Assert.Empty(state.Edits);
        var split = SongFormEditor.Split(state, original, 8, [0, 2, 4, 6, 8], [0]);
        Assert.Equal(new[] { "Opening", "Opening" }, split.Sections.Take(2).Select(s => s.Label));
        var moved = SongFormEditor.Move(split, original, 8, 1, 8);
        Assert.Equal("Opening", moved.Sections[1].Label);
        Assert.Equal("intro", moved.Sections[1].Name);
        var cleared = SongFormEditor.Rename(state, original, 8, [0], null);
        Assert.Equal(original, cleared.Sections);
        Assert.Empty(cleared.Labels);
    }

    [Fact]
    public void RebasingAllowsUnrelatedAutomaticChangesButNotChangedTypesBeingEdited()
    {
        SongPreviewSection[] predicted = [new(0, 4, "intro", false), new(4, 8, "verse", false)];
        var before = new SongFormState(predicted, []);
        var actual = new SongFormState([predicted[0], predicted[1] with { Name = "chorus" }], []);
        var editFirst = SongFormEditor.Label(before, predicted, 8, [0], ["bridge"]);
        var editSecond = SongFormEditor.Split(before, predicted, 8, [0, 2, 4, 6, 8], [1]);
        Assert.True(SongFormEditor.CanRebase(before, editFirst, actual));
        Assert.False(SongFormEditor.CanRebase(before, editSecond, actual));
    }

    [Fact]
    public async Task PredictedEditsMatchTheRealWorkerAcrossMultipleOperations()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "pyproject.toml")))
            directory = directory.Parent;
        if (directory is null) return;
        var root = directory.FullName;
        var python = Environment.GetEnvironmentVariable("AMADEUS_TEST_PYTHON") ?? Workspace.VenvPython(root);
        if (!File.Exists(python)) return;
        var temp = Directory.CreateTempSubdirectory("amadeus-song-editor-test-").FullName;
        try
        {
            var song = Path.Combine(temp, "song.wav");
            var start = new ProcessStartInfo(python)
            {
                WorkingDirectory = root, UseShellExecute = false, RedirectStandardError = true,
                RedirectStandardOutput = true, CreateNoWindow = true,
            };
            start.ArgumentList.Add("-c");
            start.ArgumentList.Add(
                "import sys, pathlib, numpy as np, soundfile as sf; " +
                "from tests.synthetic import synthetic_analysis; from amadeus.audio import analysis; " +
                "p=pathlib.Path(sys.argv[1]); c=pathlib.Path(sys.argv[2]) / '.cache'; c.mkdir(); " +
                "a=synthetic_analysis(); a.path=str(p); a.roll=np.zeros(len(a.beats)); " +
                "a.pauses=np.zeros((0,2)); sf.write(p,np.zeros(round(a.duration*1000)),1000); " +
                "analysis._save(a,*analysis.cache_paths(p,c))");
            start.ArgumentList.Add(song);
            start.ArgumentList.Add(temp);
            using var process = Process.Start(start)!;
            var stderr = await process.StandardError.ReadToEndAsync();
            await process.WaitForExitAsync();
            Assert.True(process.ExitCode == 0, stderr);
            var workspace = new Workspace(root, temp, python);
            var data = await SongPreview.Read(workspace, song, CancellationToken.None);
            Assert.Equal("ready", data.Form);
            var snapshot = data.Snapshot!;
            var state = new SongFormState(data.Sections, []);
            async Task Apply(SongFormState next)
            {
                var response = await SongPreview.Replace(workspace, song, snapshot, state.Sections,
                    next.Edits, next.Labels, CancellationToken.None);
                Assert.Equal(next.Sections, response.Sections);
                state = next;
                snapshot = snapshot with { Saved = response.Saved };
            }
            Assert.Equal(0, state.Sections[0].Start);
            Assert.Equal(snapshot.Duration, state.Sections[^1].End);
            await Apply(SongFormEditor.Split(state, data.Automatic, snapshot.Duration, data.Beats, [0]));
            await Apply(SongFormEditor.Move(state, data.Automatic, snapshot.Duration, 0, 0.2));
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [0], ["chorus"]));
            await Apply(SongFormEditor.Rename(state, data.Automatic, snapshot.Duration, [0], "Opening"));
            Assert.Equal("Opening", state.Sections[0].Label);
            await Apply(SongFormEditor.Rename(state, data.Automatic, snapshot.Duration, [0], null));
            Assert.Equal(new SongPreviewSection(0, 0.2, "chorus", true), state.Sections[0]);
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [0, 1], [null, null]));
            var last = state.Sections.Length - 1;
            await Apply(SongFormEditor.Split(state, data.Automatic, snapshot.Duration, data.Beats, [last]));
            await Apply(SongFormEditor.Move(state, data.Automatic, snapshot.Duration, last, snapshot.Duration - 0.2));
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [last + 1], ["prechorus"]));
            Assert.Equal(snapshot.Duration, state.Sections[^1].End);
            Assert.Equal("prechorus", state.Sections[^1].Name);
            var reopened = await SongPreview.Read(workspace, song, CancellationToken.None);
            Assert.Equal(state.Sections, reopened.Sections);
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [last, last + 1], [null, null]));
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [1], ["chorus"]));
            await Apply(SongFormEditor.Rename(state, data.Automatic, snapshot.Duration, [1], "Special chorus"));
            await Apply(SongFormEditor.Split(state, data.Automatic, snapshot.Duration, data.Beats, [1]));
            var boundary = state.Sections[1].End;
            var target = data.Beats.First(beat => beat > boundary + 0.1 && beat < state.Sections[2].End - 0.1);
            await Apply(SongFormEditor.Move(state, data.Automatic, snapshot.Duration, 1, target));
            await Apply(SongFormEditor.Merge(state, data.Automatic, snapshot.Duration, [1, 2]));
            await Apply(SongFormEditor.Label(state, data.Automatic, snapshot.Duration, [1], [null]));
            await Apply(SongFormEditor.Rename(state, data.Automatic, snapshot.Duration, [1], null));
            var old = snapshot;
            var independent = await SongPreview.ChangeScope(workspace, song, snapshot, state.Sections, "copy", CancellationToken.None);
            Assert.Equal("copy", independent.Saved?.Scope);
            Assert.Equal(state.Sections, independent.Sections);
            snapshot = snapshot with { Saved = independent.Saved };
            await Assert.ThrowsAsync<InvalidOperationException>(() =>
                SongPreview.ChangeScope(workspace, song, old, state.Sections, "copy", CancellationToken.None));
            var shared = await SongPreview.ChangeScope(workspace, song, snapshot, state.Sections, "shared", CancellationToken.None);
            Assert.Equal("shared", shared.Saved?.Scope);
            Assert.Equal(state.Sections, shared.Sections);
            snapshot = snapshot with { Saved = shared.Saved };
            await SongPreview.ChangeScope(workspace, song, snapshot, shared.Sections, "copy", CancellationToken.None);
            var moved = Path.Combine(temp, "renamed.wav");
            File.Move(song, moved);
            var refresh = new ProcessStartInfo(python)
            {
                WorkingDirectory = root, UseShellExecute = false, RedirectStandardError = true, CreateNoWindow = true,
            };
            refresh.ArgumentList.Add("-c");
            refresh.ArgumentList.Add(
                "import sys, pathlib, numpy as np; from tests.synthetic import synthetic_analysis; " +
                "from amadeus.audio import analysis; p=pathlib.Path(sys.argv[1]); " +
                "c=pathlib.Path(sys.argv[2]) / '.cache'; a=synthetic_analysis(); a.path=str(p); " +
                "a.roll=np.zeros(len(a.beats)); a.pauses=np.zeros((0,2)); analysis._save(a,*analysis.cache_paths(p,c))");
            refresh.ArgumentList.Add(moved);
            refresh.ArgumentList.Add(temp);
            using var refreshProcess = Process.Start(refresh)!;
            var refreshError = await refreshProcess.StandardError.ReadToEndAsync();
            await refreshProcess.WaitForExitAsync();
            Assert.True(refreshProcess.ExitCode == 0, refreshError);
            var movedData = await SongPreview.Read(workspace, moved, CancellationToken.None);
            var candidates = await SongPreview.FindRecoveryCandidates(workspace, moved, movedData.Snapshot!, CancellationToken.None);
            var selected = Assert.Single(candidates.Candidates);
            Assert.Equal(song, selected.Location);
            var recovered = await SongPreview.RecoverCopy(workspace, moved, movedData.Snapshot!, movedData.Sections,
                selected, CancellationToken.None);
            Assert.Equal("copy", recovered.Saved?.Scope);
            Assert.Equal(state.Sections, recovered.Sections);
            Assert.Equal(2, Directory.GetFiles(Path.Combine(temp, "config", "song-edits", "copies"), "*.json").Length);
        }
        finally { Directory.Delete(temp, recursive: true); }
    }

    [Fact]
    public async Task GenreWorkerSavesResetsAndRejectsStaleChoices()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "pyproject.toml")))
            directory = directory.Parent;
        if (directory is null) return;
        var root = directory.FullName;
        var python = Environment.GetEnvironmentVariable("AMADEUS_TEST_PYTHON") ?? Workspace.VenvPython(root);
        if (!File.Exists(python)) return;
        var temp = Directory.CreateTempSubdirectory("amadeus-song-genre-test-").FullName;
        try
        {
            var song = Path.Combine(temp, "song.wav");
            var start = new ProcessStartInfo(python)
            {
                WorkingDirectory = root, UseShellExecute = false, RedirectStandardError = true, CreateNoWindow = true,
            };
            start.ArgumentList.Add("-c");
            start.ArgumentList.Add("import sys, numpy as np, soundfile as sf; sf.write(sys.argv[1], np.zeros(100), 8000)");
            start.ArgumentList.Add(song);
            using var process = Process.Start(start)!;
            var stderr = await process.StandardError.ReadToEndAsync();
            await process.WaitForExitAsync();
            Assert.True(process.ExitCode == 0, stderr);
            var workspace = new Workspace(root, temp, python);
            var initial = await SongGenre.Read(workspace, song);
            Assert.Null(initial.Choice);
            var results = new List<SongGenreResult>();
            await SongGenre.ReadBatch(workspace, [song, Path.Combine(temp, "missing.wav")], results.Add, CancellationToken.None);
            Assert.Equal((initial.Content, "missing"), (results[0].Snapshot?.Content, results[0].Snapshot?.EstimateState));
            Assert.Null(results[1].Snapshot);
            Assert.False(string.IsNullOrWhiteSpace(results[1].Error));
            var saved = await SongGenre.Change(workspace, song, "rock", initial);
            Assert.Equal(("rock", "manual"), (saved.Choice, saved.Source));
            Assert.Equal("rock", (await SongGenre.Read(workspace, song)).Choice);
            await Assert.ThrowsAsync<InvalidOperationException>(() => SongGenre.Change(workspace, song, "pop", initial));
            var reset = await SongGenre.Change(workspace, song, null, saved);
            Assert.Equal((null, "auto"), (reset.Choice, reset.Source));
            Assert.True(File.Exists(Path.Combine(temp, "config", "genres.json")));
        }
        finally { Directory.Delete(temp, recursive: true); }
    }
}
