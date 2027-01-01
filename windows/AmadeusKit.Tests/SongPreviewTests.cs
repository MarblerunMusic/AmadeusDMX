using System.Text.Json;
using System.Diagnostics;
using AmadeusDMX;

namespace AmadeusKit.Tests;

public sealed class SongPreviewTests
{
    [Theory]
    [InlineData(true, false)]
    [InlineData(false, true)]
    [InlineData(true, true)]
    public void GenerationResponseReportsOnlyTheRequestedVersions(bool regular, bool timecode)
    {
        var settings = new SongLightingSettings(2, "auto", "auto", "off") { Regular = regular, Timecode = timecode };
        var json = JsonSerializer.Serialize(new
        {
            ok = true, revision = regular ? "saved" : null, regular, timecode, timecode_error = (string?)null,
        });
        var result = SongLighting.ParseGeneration(json, settings);
        Assert.Equal(regular ? "saved" : null, result.Revision);
        Assert.Equal(regular, result.Regular);
        Assert.Equal(timecode, result.Timecode);
        Assert.DoesNotContain("regular", JsonSerializer.Serialize(settings));
    }

    [Fact]
    public void GenerationResponseRejectsPretendRegularSuccessForTimecodeOnly()
    {
        var settings = new SongLightingSettings(2, "auto", "auto", "off") { Regular = false, Timecode = true };
        Assert.Throws<JsonException>(() => SongLighting.ParseGeneration(
            """{"ok":true,"revision":"fake","regular":false,"timecode":true,"timecode_error":null}""", settings));
        Assert.Throws<JsonException>(() => SongLighting.ParseGeneration(
            """{"ok":true,"revision":null,"regular":false,"timecode":false,"timecode_error":null}""", settings));
    }

    [Fact]
    public void GenerationResponseExplainsPartialSuccessInsteadOfMarkingTimecodeComplete()
    {
        var settings = new SongLightingSettings(2, "auto", "auto", "off") { Timecode = true };
        var error = Assert.Throws<InvalidOperationException>(() => SongLighting.ParseGeneration(
            """{"ok":true,"revision":"saved","regular":true,"timecode":false,"timecode_error":"separation failed"}""", settings));
        Assert.Contains("separation failed", error.Message);
        Assert.Contains("saved", error.Message);
    }

    [Fact]
    public void LiveLightingMetadataIsOptionalAndPreservesChoicesAndSongScope()
    {
        using var old = JsonDocument.Parse("""{"track":"Deck 1: song.wav","plan":[]}""");
        Assert.Empty(Hello.From(old.RootElement).LightingFields);
        using var current = JsonDocument.Parse("""
            {"track":"Deck 1: song.wav","plan":[],"genres":["pop","rock"],"live_token":"this-load",
             "lighting_fields":[{"name":"palette","choices":["warm","cool"]}]}
            """);
        var hello = Hello.From(current.RootElement);
        Assert.Equal(["pop", "rock"], hello.Genres);
        Assert.Equal(["warm", "cool"], Assert.Single(hello.LightingFields).Choices);
        using var status = JsonDocument.Parse("""
            {"deck":1,"track":"song","saved":true,"temporary":false,"token":"this-load",
             "genre_choice":"rock","lighting_temporary":true,
             "feedback_supported":true,"feedback_pending":true,"feedback_temporary":true,"feedback_blocked":true,
             "feedback_generation":"deck-load"}
            """);
        var song = LiveSongSettings.From(status.RootElement);
        Assert.Equal("this-load", song.Token);
        Assert.Equal(song.Token, hello.LiveToken);
        Assert.Equal("rock", song.GenreChoice);
        Assert.True(song.LightingTemporary);
        Assert.True(song.FeedbackSupported);
        Assert.True(song.FeedbackPending);
        Assert.True(song.FeedbackTemporary);
        Assert.True(song.FeedbackBlocked);
        Assert.Equal("deck-load", song.FeedbackGeneration);
        using var olderStatus = JsonDocument.Parse("""{"deck":1,"track":"song","saved":false,"temporary":false}""");
        var olderSong = LiveSongSettings.From(olderStatus.RootElement);
        Assert.False(olderSong.FeedbackSupported);
        Assert.False(olderSong.FeedbackPending);
        Assert.False(olderSong.FeedbackTemporary);
        Assert.False(olderSong.FeedbackBlocked);
        Assert.Null(olderSong.FeedbackGeneration);
    }

    [Fact]
    public void SongLightingTargetFollowsShowChoicesWithoutChangingTheActiveShow()
    {
        var target = new SongLightingTarget();
        var active = new SongLightingSelection("venue-a", "gear");
        target.FollowShow(active.Rig, active.Set);
        target.Choose(new("venue-b", "gear"));
        Assert.Equal(new SongLightingSelection("venue-a", "gear"), active);
        Assert.Equal(new SongLightingSelection("venue-b", "gear"), target.Selection);
        target.FollowShow(active.Rig, active.Set);
        Assert.Equal(active, target.Selection);
        active = new("venue-c", "other-gear");
        target.FollowShow(active.Rig, active.Set);
        Assert.Equal(active, target.Selection);
    }

    [Fact]
    public void EditingTargetChangesNotifyBothSongViewsOnlyWhenThePairChanges()
    {
        var target = new SongLightingTarget();
        var changes = 0;
        target.PropertyChanged += (_, args) =>
        {
            Assert.Equal(nameof(SongLightingTarget.Selection), args.PropertyName);
            changes++;
        };
        target.FollowShow("venue-a", "gear");
        target.Choose(new("venue-b", "gear"));
        target.Choose(new("venue-b", "gear"));
        target.FollowShow("venue-c", "other-gear");
        Assert.Equal(3, changes);
    }

    [Fact]
    public void LiveEditingAllowsOnlyPreparedLightingForAnInactiveSetAndRig()
    {
        var active = new SongLightingSelection("venue-a", "gear");
        Assert.True(SongLightingTarget.AllowsAccess(false, active, active));
        Assert.True(SongLightingTarget.AllowsAccess(true, active, new("venue-b", "gear")));
        Assert.True(SongLightingTarget.AllowsAccess(true, active, new("venue-a", "other-gear")));
        Assert.False(SongLightingTarget.AllowsAccess(true, active, active));
        Assert.False(SongLightingTarget.AllowsAccess(true, active, null));
        Assert.False(SongLightingTarget.AllowsAccess(true, active, new("", "gear")));
    }

    [Theory]
    [InlineData("")]
    [InlineData("Source not supported")]
    public void ExclusiveAudioExplainsWhyTheEditorCannotPlay(string message)
    {
        var details = SongPreview.PlaybackErrorDetails(message, "SourceNotSupported", unchecked((int)0xC00D4E85));
        Assert.Contains("exclusive control", details);
        Assert.Contains("DJ software", details);
        Assert.Contains("reopen this song", details);
        Assert.Contains("0xC00D4E85", details);
    }

    [Fact]
    public void PlaybackFailuresRetainNativeDetailsAndNeverDisplayAnEmptyError()
    {
        Assert.Equal("Missing codec (0x80004005)",
            SongPreview.PlaybackErrorDetails("Missing codec", "Unknown", unchecked((int)0x80004005)));
        Assert.Equal("SourceNotSupported (0x80004005)",
            SongPreview.PlaybackErrorDetails(" ", "SourceNotSupported", unchecked((int)0x80004005)));
        Assert.Equal("Unknown", SongPreview.PlaybackErrorDetails(null, "Unknown", null));
    }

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
    public void SpecialMomentsAddMoveAndDeleteOnTheDisplayedSongTimeline()
    {
        SongPreviewSection[] sections =
        [
            new(0, 10, "intro", false),
            new(10, 30, "prechorus", false),
            new(30, 80, "chorus", false),
            new(80, 100, "outro", false),
        ];
        var moments = SpecialMomentEditor.Add([], "hit", 5, 0.2, sections, 100);
        Assert.Single(moments);
        Assert.Equal(5, moments[0].Time);
        Assert.Equal(0.2, moments[0].Duration);
        var dropped = SpecialMomentEditor.Add(moments, "prechorus_drop", 30, 2, sections, 100);
        Assert.Equal(2, dropped.Length);
        var moved = SpecialMomentEditor.Move(dropped, dropped[1].Id, 28, [27.5, 30.0], sections, 100);
        Assert.Equal(27.5, moved[1].Time);
        Assert.Equal(4.5, moved[1].Duration);
        Assert.Equal(32, moved[1].Release);
        moved = SpecialMomentEditor.Move(moved, moved[1].Id, 35, [], sections, 100, "release");
        moved = SpecialMomentEditor.Move(moved, moved[1].Id, 34, [], sections, 100, "end");
        Assert.Equal(34, moved[1].Time + moved[1].Duration);
        Assert.Equal(35, moved[1].Release);
        Assert.Single(SpecialMomentEditor.Delete(moved, moved[0].Id));
    }

    [Fact]
    public void SpecialMomentValidationAllowsOverlapButProtectsSectionAndEndBoundaries()
    {
        SongPreviewSection[] sections =
        [
            new(0, 10, "intro", false),
            new(10, 30, "prechorus", false),
            new(30, 80, "chorus", false),
            new(80, 100, "outro", false),
        ];
        var hit = new SongSpecialMoment(Guid.NewGuid().ToString(), "hit", 30, 0.2);
        var hard = new SongSpecialMoment(Guid.NewGuid().ToString(), "hard_transition", 30, 0);
        SpecialMomentEditor.Validate([hit, hard], sections, 100);
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Validate(
            [new(Guid.NewGuid().ToString(), "hard_transition", 31, 0)], sections, 100));
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Validate(
            [new(Guid.NewGuid().ToString(), "final_hit_fade", 94, 5)], sections, 100));
    }

    [Fact]
    public void MovingHitToSongEndKeepsItsEntireDurationInsideTheSong()
    {
        SongPreviewSection[] sections = [new(0, 100, "intro", false)];
        var hit = new SongSpecialMoment(Guid.NewGuid().ToString(), "hit", 5, 0.2);
        var moved = SpecialMomentEditor.Move([hit], hit.Id, 100, [99.9], sections, 100);
        Assert.Equal(99.8, moved[0].Time, 6);
        Assert.Equal(0.2, moved[0].Duration);
    }

    [Fact]
    public void HitLeadUpAndHitMoveIndependentlyAndRoundTrip()
    {
        SongPreviewSection[] sections = [new(0, 100, "intro", false)];
        var moments = SpecialMomentEditor.Add([], "hit", 5, 0.2, sections, 100);
        var id = moments[0].Id;
        Assert.Equal(4, moments[0].LeadStart);
        Assert.Equal(0.3, moments[0].LeadLevel);
        moments = SpecialMomentEditor.Move(moments, id, 2.8, [2.5, 3.5], sections, 100, "lead");
        Assert.Equal(2.5, moments[0].LeadStart);
        Assert.Equal(5, moments[0].Time);
        moments = SpecialMomentEditor.Move(moments, id, 6, [], sections, 100);
        Assert.Equal(2.5, moments[0].LeadStart);
        Assert.Equal(6, moments[0].Time);
        moments = SpecialMomentEditor.Update(moments, id, "hit", 6, 0.2, sections, 100,
            leadStart: 2.5, leadLevel: 0.4);
        Assert.Equal(moments[0], JsonSerializer.Deserialize<SongSpecialMoment>(JsonSerializer.Serialize(moments[0])));
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Update(
            moments, id, "hit", 6, 0.2, sections, 100, leadStart: 7, leadLevel: 0.4));
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Update(
            moments, id, "hit", 6, 0.2, sections, 100, leadStart: 2.5, leadLevel: 1.1));
    }

    [Fact]
    public void NewHitLeadUpUsesTwoBeatsIncludingVariableTempoAndGridEdges()
    {
        SongPreviewSection[] sections = [new(0, 100, "intro", false)];
        var hit = SpecialMomentEditor.Add([], "hit", 2.2, 0.2, sections, 100,
            beats: [0, 0.5, 1.1, 1.8, 2.6])[0];
        Assert.Equal(0.8, hit.LeadStart!.Value, 6);
        Assert.Equal(8, SpecialMomentEditor.HitLeadStart(9, [10, 10.5, 11]), 6);
        Assert.Equal(11, SpecialMomentEditor.HitLeadStart(12, [10, 10.5, 11]), 6);
        Assert.Equal(0, SpecialMomentEditor.HitLeadStart(0.3, [0, 0.5, 1]), 6);
        Assert.Equal(4, SpecialMomentEditor.HitLeadStart(5, []), 6);
    }

    [Fact]
    public void MomentSelectionSupportsRangesAndIndividualToggles()
    {
        var moments = Enumerable.Range(1, 4)
            .Select(time => new SongSpecialMoment(Guid.NewGuid().ToString(), "hit", time, 0.2)).ToArray();
        HashSet<string> selected = [];
        var anchor = SpecialMomentEditor.Select(moments, selected, null, moments[0].Id, false, false);
        anchor = SpecialMomentEditor.Select(moments, selected, anchor, moments[2].Id, true, false);
        Assert.True(selected.SetEquals(moments.Take(3).Select(moment => moment.Id)));
        anchor = SpecialMomentEditor.Select(moments, selected, anchor, moments[1].Id, false, true);
        Assert.True(selected.SetEquals([moments[0].Id, moments[2].Id]));
        SpecialMomentEditor.Select(moments, selected, anchor, moments[3].Id, true, true);
        Assert.True(selected.SetEquals(moments.Select(moment => moment.Id)));
        Assert.Throws<InvalidOperationException>(() =>
            SpecialMomentEditor.Select(moments, selected, anchor, Guid.NewGuid().ToString(), false, false));
    }

    [Fact]
    public void HitEndMarkerTracksTheActualFlashEnd()
    {
        SongPreviewSection[] sections = [new(0, 100, "intro", false)];
        var hit = new SongSpecialMoment(Guid.NewGuid().ToString(), "hit", 5, 0.2, LeadStart: 4, LeadLevel: 0.3);
        Assert.Equal((4.0, 5.2), SpecialMomentEditor.Bounds(hit));
        var moved = SpecialMomentEditor.Move([hit], hit.Id, 5.8, [], sections, 100, "end")[0];
        Assert.Equal(5, moved.Time);
        Assert.Equal(4, moved.LeadStart);
        Assert.Equal(5.8, SpecialMomentEditor.Bounds(moved).End, 6);
        Assert.Equal(0.2, SpecialMomentEditor.Move([hit], hit.Id, 5.2, [5, 5.5], sections, 100, "end")[0].Duration, 6);
        Assert.Equal(0.05, SpecialMomentEditor.Move([hit], hit.Id, 5, [], sections, 100, "end")[0].Duration, 6);
        Assert.Equal(2, SpecialMomentEditor.Move([hit], hit.Id, 30, [], sections, 100, "end")[0].Duration, 6);
    }

    [Fact]
    public void CopyAndPastePreservesRelativeTimingAndUsesNewIds()
    {
        SongPreviewSection[] sections = [new(0, 100, "intro", false)];
        var hit = new SongSpecialMoment(Guid.NewGuid().ToString(), "hit", 10, 0.2, LeadStart: 9, LeadLevel: 0.4);
        var drop = new SongSpecialMoment(Guid.NewGuid().ToString(), "prechorus_drop", 12, 2, Release: 15);
        var (pasted, ids) = SpecialMomentEditor.Paste([hit, drop], [hit, drop], 20, sections, 100);
        Assert.Equal(4, pasted.Length);
        Assert.Equal(2, ids.Distinct().Count());
        var copyHit = Assert.Single(pasted, moment => moment.Id == ids[0]);
        var copyDrop = Assert.Single(pasted, moment => moment.Id == ids[1]);
        Assert.Equal((20.0, 21.2), SpecialMomentEditor.Bounds(copyHit));
        Assert.Equal(21, copyHit.Time);
        Assert.Equal(0.4, copyHit.LeadLevel);
        Assert.Equal(23, copyDrop.Time);
        Assert.Equal(26, copyDrop.Release);
        Assert.DoesNotContain(ids, id => id == hit.Id || id == drop.Id);
        var remaining = SpecialMomentEditor.Delete(pasted, ids.ToHashSet());
        Assert.Equal(new[] { hit, drop }, remaining);
        Assert.Throws<InvalidOperationException>(() =>
            SpecialMomentEditor.Paste([hit, drop], [hit, drop], 99, sections, 100));
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Delete([hit], ids.ToHashSet()));
    }

    [Fact]
    public void PastedTransitionsSnapAndFinalFadesRemainInTheLastSection()
    {
        SongPreviewSection[] sections = [new(0, 80, "verse", false), new(80, 100, "chorus", false)];
        var hard = new SongSpecialMoment(Guid.NewGuid().ToString(), "hard_transition", 80, 0);
        var (pastedHard, hardIds) = SpecialMomentEditor.Paste([hard], [hard], 79.9, sections, 100);
        Assert.Equal(80, pastedHard.Single(moment => moment.Id == hardIds[0]).Time);
        var fade = new SongSpecialMoment(Guid.NewGuid().ToString(), "final_hit_fade", 95, 5);
        var (pastedFade, fadeIds) = SpecialMomentEditor.Paste([fade], [fade], 90, sections, 100);
        var copy = pastedFade.Single(moment => moment.Id == fadeIds[0]);
        Assert.Equal(90, copy.Time);
        Assert.Equal(10, copy.Duration);
        Assert.Throws<InvalidOperationException>(() => SpecialMomentEditor.Paste([fade], [fade], 70, sections, 100));
    }

    [Fact]
    public void MovingFinalFadeKeepsItsEndAtTheSongEnd()
    {
        SongPreviewSection[] sections = [new(0, 100, "outro", false)];
        var moment = new SongSpecialMoment(Guid.NewGuid().ToString(), "final_hit_fade", 95, 5);
        var moved = SpecialMomentEditor.Move([moment], moment.Id, 92, [], sections, 100);
        Assert.Equal(92, moved[0].Time);
        Assert.Equal(8, moved[0].Duration);
    }

    [Fact]
    public void MovingFinalFadeClampsToTheFinalSectionAndMaximumDuration()
    {
        SongPreviewSection[] sections =
        [
            new(0, 80, "verse", false),
            new(80, 100, "outro", false),
        ];
        var moment = new SongSpecialMoment(Guid.NewGuid().ToString(), "final_hit_fade", 95, 5);
        var moved = SpecialMomentEditor.Move([moment], moment.Id, 10, [], sections, 100);
        Assert.Equal(80, moved[0].Time);
        Assert.Equal(20, moved[0].Duration);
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
        var moment = new SongSpecialMoment("39e46d1d-5c3f-4854-9b11-fb9019d512e0", "hit", 0.5, 0.2);
        var withMoments = valid.Replace("\"source\":", "\"moments\":["
            + JsonSerializer.Serialize(moment) + "],\"moment_revision\":\"revision\",\"source\":");
        Assert.Equal(moment, Assert.Single(SongPreview.Parse(withMoments).Moments!));
        var invalidLead = moment with { LeadStart = 0.6, LeadLevel = 0.3 };
        Assert.Throws<JsonException>(() => SongPreview.Parse(valid.Replace("\"source\":", "\"moments\":[" +
            JsonSerializer.Serialize(invalidLead) + "],\"moment_revision\":\"revision\",\"source\":")));
        Assert.Equal("virtualdj_fluid", SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"virtualdj_fluid\",\"source\":")).GridStatus);
        Assert.Equal("mixxx", SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"mixxx\",\"source\":")).GridStatus);
        Assert.Equal("djay", SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"djay\",\"source\":")).GridStatus);
        Assert.Throws<JsonException>(() => SongPreview.Parse(valid.Replace("\"source\":", "\"grid_status\":\"invalid-source\",\"source\":")));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(0, [0.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [1.5f], [])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(Preview(2, [0.5f],
            [new { start = 1.0, end = 0.5, name = "verse", manual = true }])));
        Assert.Throws<JsonException>(() => SongPreview.Parse(withMoments.Replace("\"kind\":\"hit\"", "\"kind\":\"unknown\"")));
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
    public void LightingResponsesRequireConsistentSettingsAndRevision()
    {
        var settings = new SongLightingSettings(4, "beat", "boost", "off");
        var json = JsonSerializer.Serialize(new
        {
            ok = true, rig = "selected-rig", rig_label = "set on rig", song_key = "song", revision = "revision", settings,
        });
        var info = SongLighting.ParseInfo(json);
        Assert.Equal(settings, info.Settings);
        Assert.DoesNotContain("\"Valid\"", json);
        Assert.Throws<JsonException>(() => SongLighting.ParseInfo(json.Replace("\"revision\":\"revision\"", "\"revision\":null")));
        Assert.Throws<JsonException>(() => SongLighting.ParseInfo(json.Replace("\"intensity\":4", "\"intensity\":6")));
        Assert.Throws<JsonException>(() => SongLighting.ParseInfo(json.Replace("\"movement\":\"beat\"", "\"movement\":\"invalid\"")));
    }

    [Fact]
    public void LightingDraftKeepsChangesAcrossSelectionsAndSupportsUndoAndSave()
    {
        var field = new SongLightingField("palette", ["warm", "cool"]);
        Dictionary<string, SongLightingCell> Section(bool manual = false, string? value = null) =>
            new() { ["palette"] = new SongLightingCell(manual, value, ["warm"]) };
        var data = new SongLightingEditorData(true, "rig", "set", "old", [field],
            [Section(), Section(true, "cool"), Section()]);
        var draft = new SongLightingDraft(data);
        draft.Set([0, 1], "palette", new SongLightingValue(true, null));
        draft.Set([2], "palette", new SongLightingValue(true, "cool"));
        Assert.Null(draft.Get(0, "palette").Value);
        Assert.Equal("cool", draft.Get(2, "palette").Value);
        draft.Undo();
        Assert.False(draft.Get(2, "palette").Manual);
        draft.Redo();
        Assert.Equal(2, draft.Operations().Length);
        draft.Accept("new");
        Assert.False(draft.Dirty);
        Assert.False(draft.CanUndo);
        Assert.Equal("new", draft.Data.Revision);
        Assert.True(draft.Get(0, "palette").Manual);
        Assert.Null(draft.Get(0, "palette").Value);
        Assert.Equal("cool", draft.Get(2, "palette").Value);
        Assert.False(data.Sections[0]["palette"].Manual);
    }

    [Fact]
    public void LightingDraftRestoringOriginalRemovesChangeAndDiscardPreservesSavedValues()
    {
        var field = new SongLightingField("palette", ["warm", "cool"]);
        var data = new SongLightingEditorData(true, "rig", "set", "revision", [field],
            [new Dictionary<string, SongLightingCell> { ["palette"] = new(true, "cool", ["warm"]) }]);
        var draft = new SongLightingDraft(data);
        draft.Set([0], "palette", new SongLightingValue(false, null));
        Assert.True(draft.Dirty);
        draft.Set([0], "palette", new SongLightingValue(true, "cool"));
        Assert.False(draft.Dirty);
        draft.Undo();
        Assert.True(draft.Dirty);
        draft.Discard();
        Assert.Equal(new SongLightingValue(true, "cool"), draft.Get(0, "palette"));
        Assert.Throws<ArgumentException>(() => draft.Set([0], "palette", new SongLightingValue(true, "invalid")));
    }

    [Fact]
    public void SelectedFieldFillsAreAtomicAndUndoAsOneOperation()
    {
        var data = new SongLightingEditorData(true, "rig", "set", "revision",
            [new("palette", ["warm", "cool"]), new("head_light", ["off", "pulse"])],
            Enumerable.Range(0, 3).Select(_ => new Dictionary<string, SongLightingCell>
            {
                ["palette"] = new(false, null, ["warm"]), ["head_light"] = new(false, null, ["pulse"]),
            }).ToArray());
        var draft = new SongLightingDraft(data);
        Assert.Throws<ArgumentException>(() => draft.Apply(
            [new([0], "palette", false, "cool"), new([1], "head_light", false, "invalid")]));
        Assert.False(draft.Dirty);
        Assert.False(draft.CanUndo);
        draft.Set([2], "palette", new(true, "cool"));
        draft.Apply([new([0, 1], "palette", false, "cool"), new([0, 1], "head_light", false, "off")]);
        draft.Undo();
        Assert.False(draft.Get(0, "palette").Manual);
        Assert.Equal("cool", draft.Get(2, "palette").Value);
        draft.Redo();
        draft.Apply([new([0], "palette", true, null)]);
        Assert.False(draft.Get(0, "palette").Manual);
        Assert.Equal("off", draft.Get(0, "head_light").Value);
        Assert.Equal("cool", draft.Get(1, "palette").Value);
    }

    [Fact]
    public void MissingLightingHonoursConditionalFieldsAndExplicitOff()
    {
        var data = new SongLightingEditorData(true, "rig", "set", "revision",
            [new("beam_fx", ["open", "gobo"]), new("gobo_style", ["dots"]), new("head_light", ["off", "pulse"])],
            [new Dictionary<string, SongLightingCell>
            {
                ["beam_fx"] = new(false, null, ["open"]), ["gobo_style"] = new(true, null, ["dots"]),
                ["head_light"] = new(true, "off", ["pulse"]),
            }]);
        var draft = new SongLightingDraft(data);
        Assert.Empty(draft.MissingFields(0));
        draft.Set([0], "beam_fx", new(true, "gobo"));
        Assert.Equal(["gobo_style"], draft.MissingFields(0));
        draft.Set([0], "head_light", new(true, null));
        Assert.Contains("head_light", draft.MissingFields(0));
        draft.Set([0], "head_light", new(true, "off"));
        Assert.DoesNotContain("head_light", draft.MissingFields(0));
        var unsupported = data with { Fields = [new("beam_fx", ["open", "gobo"]) { Unavailable = ["gobo"] },
            data.Fields[1], data.Fields[2]] };
        Assert.Throws<ArgumentException>(() => new SongLightingDraft(unsupported).Set([0], "beam_fx", new(true, "gobo")));
    }

    [Fact]
    public void LaserOffDoesNotRequireBlankMovementOrColour()
    {
        var data = new SongLightingEditorData(true, "rig", "set", "revision",
            [new("laser_look", ["off", "fan"]), new("laser_move", ["scan"]), new("laser_color", ["base"])],
            [new Dictionary<string, SongLightingCell>
            {
                ["laser_look"] = new(false, null, ["off"]), ["laser_move"] = new(true, null, ["scan"]),
                ["laser_color"] = new(true, null, ["base"]),
            }]);
        var draft = new SongLightingDraft(data);
        Assert.Empty(draft.MissingFields(0));
        draft.Set([0], "laser_look", new(true, "fan"));
        Assert.Equal(["laser_move", "laser_color"], draft.MissingFields(0));
        draft.Undo();
        Assert.Empty(draft.MissingFields(0));
    }

    [Fact]
    public void IndependentRoleDraftDistinguishesInheritanceBlankOffAndUndo()
    {
        var data = new SongLightingEditorData(true, "rig", "set", "revision",
            [new("palette", ["warm", "cool"]), new("primary_mover__enabled", ["inherit", "true", "false"]),
                new("primary_mover__palette", ["inherit", "warm", "cool"])],
            [new Dictionary<string, SongLightingCell>
            {
                ["palette"] = new(false, null, ["warm"]),
                ["primary_mover__enabled"] = new(false, null, ["true"]),
                ["primary_mover__palette"] = new(false, null, ["cool"]),
            }]);
        var draft = new SongLightingDraft(SongLighting.ParseEditor(JsonSerializer.Serialize(data), 1));
        draft.Set([0], "primary_mover__palette", new(true, "inherit"));
        Assert.Equal("inherit", draft.Get(0, "primary_mover__palette").Value);
        Assert.False(draft.Get(0, "palette").Manual);
        draft.Set([0], "primary_mover__palette", new(true, null));
        Assert.Contains("primary_mover__palette", draft.MissingFields(0));
        draft.Set([0], "primary_mover__enabled", new(true, "false"));
        Assert.Empty(draft.MissingFields(0));
        draft.Undo();
        Assert.Contains("primary_mover__palette", draft.MissingFields(0));
        draft.Apply([new([0], "primary_mover__palette", true, null)]);
        Assert.False(draft.Get(0, "primary_mover__palette").Manual);
    }

    [Fact]
    public void LightingEditorAcceptsAnEmptyFeaturedGroupWithoutTreatingItAsABlank()
    {
        var editor = new SongLightingEditorData(true, "rig", "set", "revision",
            [new SongLightingField("featured", ["", "front"])],
            [new Dictionary<string, SongLightingCell> { ["featured"] = new(false, null, [""]) }]);
        var parsed = SongLighting.ParseEditor(JsonSerializer.Serialize(editor), 1);
        var draft = new SongLightingDraft(parsed);
        draft.Set([0], "featured", new SongLightingValue(true, ""));
        var operation = Assert.Single(draft.Operations());
        Assert.False(operation.Inherit);
        Assert.Equal("", operation.Value);
        draft.Set([0], "featured", new SongLightingValue(true, null));
        Assert.Null(Assert.Single(draft.Operations()).Value);
        var invalid = editor with { Fields = [new SongLightingField("palette", ["", "warm"])] };
        Assert.Throws<JsonException>(() => SongLighting.ParseEditor(JsonSerializer.Serialize(invalid), 1));
    }

    [Fact]
    public void LightingEditorGroupsAllRequestedControlsAndKeepsUnknownOnesVisible()
    {
        string[][] expected =
        [
            ["intensity", "palette"],
            ["par_base", "par_accent", "trigger"],
            ["head_light", "movement", "formation", "aim", "head_color", "beam_fx", "gobo_style",
                "dynamics", "move_clock", "head_trigger"],
            ["grouping", "featured", "movement2", "formation2", "layer_split", "base_glow"],
            ["wall_cells", "fog", "future_field"],
        ];
        var fields = expected.SelectMany(group => group).Reverse()
            .Select(name => new SongLightingField(name, ["value"])).ToArray();
        var grouped = SongLightingLayout.Arrange(fields);
        Assert.Equal(["Moment", "PARs", "Moving heads", "Groups", "More"], grouped.Select(group => group.Title));
        for (var i = 0; i < expected.Length; i++)
            Assert.Equal(expected[i], grouped[i].Fields.Select(field => field.Name));
        var filtered = SongLightingLayout.Arrange([new SongLightingField("fog", ["light"])]);
        Assert.Equal("More", Assert.Single(filtered).Title);
    }

    [Fact]
    public async Task LightingWorkerSavesSelectedRigAndRejectsStaleReplacement()
    {
        var directory = new DirectoryInfo(AppContext.BaseDirectory);
        while (directory is not null && !File.Exists(Path.Combine(directory.FullName, "pyproject.toml")))
            directory = directory.Parent;
        if (directory is null) return;
        var root = directory.FullName;
        var python = Environment.GetEnvironmentVariable("AMADEUS_TEST_PYTHON") ?? Workspace.VenvPython(root);
        if (!File.Exists(python)) return;
        var temp = Directory.CreateTempSubdirectory("amadeus-lighting-test-").FullName;
        try
        {
            var song = Path.Combine(temp, "song.wav");
            var workspace = new Workspace(root, temp, python);
            var start = new ProcessStartInfo(python)
            {
                WorkingDirectory = root, UseShellExecute = false, RedirectStandardError = true,
                RedirectStandardOutput = true, CreateNoWindow = true,
            };
            foreach (var (key, value) in workspace.Environment) start.Environment[key] = value;
            start.ArgumentList.Add("-c");
            start.ArgumentList.Add(
                "import sys, pathlib, json, numpy as np, soundfile as sf; " +
                "from tests.synthetic import synthetic_analysis; from amadeus.audio import analysis; " +
                "from amadeus.rig import store; p=pathlib.Path(sys.argv[1]); c=pathlib.Path(sys.argv[2]) / '.cache'; c.mkdir(); " +
                "a=synthetic_analysis(); a.path=str(p); a.roll=np.zeros(len(a.beats)); a.pauses=np.zeros((0,2)); " +
                "sf.write(p,np.zeros(round(a.duration*1000)),1000); analysis._save(a,*analysis.cache_paths(p,c)); " +
                "doc=json.loads((pathlib.Path(sys.argv[3]) / 'tests' / 'sets' / 'small.json').read_text()); " +
                "gear,venue=store.split(doc,'test',{}); store.sets.save('test',gear); store.rigs.save('test',venue)");
            start.ArgumentList.Add(song);
            start.ArgumentList.Add(temp);
            start.ArgumentList.Add(root);
            using var process = Process.Start(start)!;
            var stderr = await process.StandardError.ReadToEndAsync();
            await process.WaitForExitAsync();
            Assert.True(process.ExitCode == 0, stderr);
            var preview = await SongPreview.Read(workspace, song, CancellationToken.None);
            Assert.Equal("ready", preview.Form);
            var selection = new SongLightingSelection("test", "test");
            var opened = await SongLighting.Inspect(workspace, song, preview.Snapshot!, selection, CancellationToken.None);
            Assert.Null(opened.Revision);
            var settings = new SongLightingSettings(3, "beat", "boost", "off");
            var generated = await SongLighting.Generate(workspace, song, preview.Snapshot!, preview.Sections, selection, opened, settings);
            var revision = Assert.IsType<string>(generated.Revision);
            var saved = await SongLighting.Inspect(workspace, song, preview.Snapshot!, selection, CancellationToken.None);
            Assert.Equal(revision, saved.Revision);
            Assert.Equal(settings, saved.Settings);
            await Assert.ThrowsAsync<InvalidOperationException>(() =>
                SongLighting.Generate(workspace, song, preview.Snapshot!, preview.Sections, selection, opened, settings));
            Assert.Equal(revision, (await SongLighting.Inspect(workspace, song, preview.Snapshot!, selection, CancellationToken.None)).Revision);
            var editor = await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None);
            Assert.Equal(revision, editor.Revision);
            Assert.Contains(editor.Fields, field => field.Name == "palette");
            var draft = new SongLightingDraft(editor);
            draft.Set([0], "palette", new SongLightingValue(true, "warm"));
            var firstRevision = await SongLighting.SaveEditor(workspace, song, preview.Snapshot!, selection,
                draft.Data, draft.Operations());
            draft.Accept(firstRevision);
            draft.Set([0], "palette", new SongLightingValue(true, "cool"));
            var secondRevision = await SongLighting.SaveEditor(workspace, song, preview.Snapshot!, selection,
                draft.Data, draft.Operations());
            draft.Accept(secondRevision);
            var edited = await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None);
            Assert.True(edited.Sections[0]["palette"].Manual);
            Assert.Equal("cool", edited.Sections[0]["palette"].Value);
            Assert.Equal(secondRevision, edited.Revision);
            Assert.NotEqual(firstRevision, secondRevision);
            await Assert.ThrowsAsync<InvalidOperationException>(() =>
                SongLighting.SaveEditor(workspace, song, preview.Snapshot!, selection, editor,
                    [new SongLightingOperation([0], "palette", false, "warm")]));
            Assert.Equal(edited.Revision, (await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None)).Revision);
            var history = await SongLighting.History(workspace, song, preview.Snapshot!, selection, CancellationToken.None);
            Assert.Equal(edited.Revision, history.Revision);
            Assert.Contains(history.Versions, item => item.Revision == revision);
            await SongLighting.Restore(workspace, song, preview.Snapshot!, selection, history, revision);
            var restored = await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None);
            Assert.False(restored.Sections[0]["palette"].Manual);
            var received = new List<SongPreparationStatus>();
            var statuses = await SongPreparationStatuses.Read(workspace, workspace.Environment, [song], CancellationToken.None,
                selection, received.Add);
            Assert.Equal(statuses, received);
            Assert.Equal("saved", Assert.Single(received).Show);
            Assert.Equal("missing", received[0].Timecode);
            await Assert.ThrowsAsync<InvalidOperationException>(() =>
                SongLighting.Restore(workspace, song, preview.Snapshot!, selection, history, revision));
            var filling = new SongLightingDraft(restored);
            filling.Set([2], "palette", new(true, "warm"));
            var filled = await SongLighting.Fill(workspace, song, preview.Snapshot!, selection, restored, [0, 1],
                ["palette", "head_light"], filling.Operations(), settings, true, CancellationToken.None);
            Assert.Equal(4, filled.Length);
            Assert.Equal(restored.Revision, (await SongLighting.Inspect(workspace, song, preview.Snapshot!,
                selection, CancellationToken.None)).Revision);
            filling.Apply(filled);
            var filledRevision = await SongLighting.SaveEditor(workspace, song, preview.Snapshot!, selection,
                restored, filling.Operations());
            filling.Accept(filledRevision);
            var changedSettings = settings with { Intensity = 5 };
            var keptRevision = await SongLighting.KeepSettings(workspace, song, preview.Snapshot!, selection,
                filling.Data, changedSettings);
            var kept = await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None);
            Assert.Equal(keptRevision, kept.Revision);
            Assert.Equal(changedSettings, kept.Settings);
            Assert.Equal("warm", kept.Sections[2]["palette"].Value);
            await SongLighting.Generate(workspace, song, preview.Snapshot!, preview.Sections, selection,
                new SongLightingInfo(true, kept.Rig, kept.RigLabel, song, kept.Revision, kept.Settings),
                settings with { Blank = true, Director = "rules" });
            var blank = await SongLighting.OpenEditor(workspace, song, preview.Snapshot!, selection,
                preview.Sections.Length, CancellationToken.None);
            Assert.All(blank.Sections.SelectMany(section => section.Values),
                cell => Assert.True(cell.Manual && cell.Value is null));
        }
        finally { Directory.Delete(temp, recursive: true); }
    }

    static SongPreviewData ReadyLightingPreview()
    {
        var snapshot = new SongEditSnapshot("content", "location", 4, null);
        SongPreviewSection[] sections = [new(0, 4, "verse", false)];
        return new SongPreviewData("song", 4, [], sections, sections, [], [], "ready", null, snapshot);
    }

    [Fact]
    public async Task LightingBatchPreflightReportsFailuresAndDeduplicatesByShowIdentity()
    {
        var workspace = new Workspace("root");
        var selection = new SongLightingSelection("rig", "set");
        var preview = ReadyLightingPreview();
        Task<SongPreviewData> Read(Workspace _, string path, CancellationToken __) =>
            path == "unanalysed" ? Task.FromResult(preview with { Form = "missing" }) : Task.FromResult(preview);
        Task<SongLightingInfo> Inspect(Workspace _, string path, SongEditSnapshot __, SongLightingSelection ___, CancellationToken ____) =>
            Task.FromResult(new SongLightingInfo(true, "rig", "set on rig",
                path.StartsWith("shared") ? "shared" : path, path == "shared-a" ? "old" : null,
                path == "shared-a" ? new SongLightingSettings(2, "auto", "auto", "off") : null));
        var inspected = new List<(string Path, string? Error)>();
        var result = await SongLightingBatch.Inspect(workspace,
            ["shared-a", "shared-b", "copy-a", "copy-b", "unanalysed"], selection, null, CancellationToken.None, Read, Inspect,
            (path, error) => inspected.Add((path, error)));
        Assert.Equal(new[] { "shared-a", "copy-a", "copy-b" }, result.Candidates.Select(c => c.Path));
        Assert.Equal("old", result.Candidates[0].Info.Revision);
        Assert.Equal(1, result.Duplicates);
        Assert.Equal("unanalysed", Assert.Single(result.Failures).Path);
        Assert.Equal(["shared-a", "shared-b", "copy-a", "copy-b", "unanalysed"], inspected.Select(item => item.Path));
        Assert.All(inspected.Take(4), item => Assert.Null(item.Error));
        Assert.Equal(result.Failures[0].Error, inspected[4].Error);
    }

    [Fact]
    public async Task LightingBatchStopsOnlyAfterActiveGenerationCompletes()
    {
        var workspace = new Workspace("root");
        var selection = new SongLightingSelection("rig", "set");
        var settings = new SongLightingSettings(2, "auto", "auto", "off");
        var preview = ReadyLightingPreview();
        var info = new SongLightingInfo(true, "rig", "set", "key", null, null);
        var inspection = new SongLightingInspection(
            [new("first", preview, info), new("second", preview, info)], [], 0);
        var started = new TaskCompletionSource(TaskCreationOptions.RunContinuationsAsynchronously);
        var finish = new TaskCompletionSource<SongLightingGenerationResult>(TaskCreationOptions.RunContinuationsAsynchronously);
        var calls = new List<string>();
        Task<SongLightingGenerationResult> Generate(Workspace _, string path, SongEditSnapshot __, SongPreviewSection[] ___,
            SongLightingSelection ____, SongLightingInfo _____, SongLightingSettings ______)
        {
            calls.Add(path);
            started.SetResult();
            return finish.Task;
        }
        using var cancellation = new CancellationTokenSource();
        var running = SongLightingBatch.Generate(workspace, inspection, selection, settings, null, cancellation.Token, Generate);
        await started.Task;
        cancellation.Cancel();
        Assert.False(running.IsCompleted);
        finish.SetResult(new("saved", true, false));
        var result = await running;
        Assert.True(result.Stopped);
        Assert.Equal(1, result.Completed);
        Assert.Empty(result.Failures);
        Assert.Equal(new[] { "first" }, calls);
    }

    [Theory]
    [InlineData(true, false)]
    [InlineData(false, true)]
    [InlineData(true, true)]
    public async Task LightingBatchContinuesAfterRevisionConflictAndReportsEachFailure(bool regular, bool timecode)
    {
        var workspace = new Workspace("root");
        var selection = new SongLightingSelection("rig", "set");
        var settings = new SongLightingSettings(2, "auto", "auto", "off") { Regular = regular, Timecode = timecode };
        var preview = ReadyLightingPreview();
        var info = new SongLightingInfo(true, "rig", "set", "key", "old", settings);
        var inspection = new SongLightingInspection(
            [new("stale", preview, info), new("good", preview, info)], [new("missing", "no analysis")], 0);
        Task<SongLightingGenerationResult> Generate(Workspace _, string path, SongEditSnapshot __, SongPreviewSection[] ___,
            SongLightingSelection ____, SongLightingInfo _____, SongLightingSettings ______) =>
            path == "stale" ? Task.FromException<SongLightingGenerationResult>(new InvalidOperationException("changed"))
                : Task.FromResult(new SongLightingGenerationResult(regular ? "saved" : null, regular, timecode));
        var generated = new List<string>();
        var failed = new List<(string Path, string Error)>();
        var notifications = new List<string>();
        var result = await SongLightingBatch.Generate(workspace, inspection, selection, settings, null, CancellationToken.None,
            Generate, path => { generated.Add(path); notifications.Add(path); },
            (path, error) => { failed.Add((path, error)); notifications.Add(path); });
        Assert.Equal(1, result.Completed);
        Assert.False(result.Stopped);
        Assert.Equal(new[] { "missing", "stale" }, result.Failures.Select(f => f.Path));
        Assert.Equal(new[] { "good" }, generated);
        Assert.Equal("changed", result.Failures[1].Error);
        Assert.Equal(("stale", "changed"), Assert.Single(failed));
        Assert.Equal(["stale", "good"], notifications);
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
