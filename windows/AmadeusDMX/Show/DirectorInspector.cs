// What the director decided for the phrase that is playing (or the one you pick).
using static AmadeusDMX.Formatting;

namespace AmadeusDMX;

public sealed class DirectorInspector(AppModel model)
{
    int? _pinned;
    string? _shown;
    bool _rememberGenre;
    string? _genreToken;
    int? _feedbackDeck;
    string? _feedbackToken;
    string? _feedbackGeneration;
    TextBox _feedbackInput = null!;
    FrameworkElement _feedbackHost = null!;
    TextBlock _feedbackBlocked = null!;
    FrameworkElement _feedbackPending = null!;
    Button _feedbackSend = null!;
    Button _feedbackRestore = null!;
    Button _feedbackSave = null!;
    readonly ContentControl _host = new() { HorizontalContentAlignment = HorizontalAlignment.Stretch, VerticalContentAlignment = VerticalAlignment.Stretch, IsTabStop = false };

    public FrameworkElement Build()
    {
        // The editor stays in the visual tree while the phrase details below it are rebuilt.
        var feedback = BuildFeedback();
        var scroll = UI.Scroll(UI.VStack(0, feedback, _host));
        scroll.Bind(model.Feed, [nameof(LiveFeed.Hello), nameof(LiveFeed.State), nameof(LiveFeed.Phrase),
            nameof(LiveFeed.Decks), nameof(LiveFeed.Arc)], _ => Refresh());
        return scroll;
    }

    void Refresh(bool force = false)
    {
        var feed = model.Feed;
        var h = feed.Hello;
        var running = h is not null && feed.State == FeedState.Connected && h.Phrases.Count > 0;
        var i = running ? Director.Shown(_pinned, feed.Phrase, h!.Phrases.Count) : -1;
        var note = running && h!.Phrases[i].Source == "rules" ? Director.RulesNote(feed.Decks) : "";
        var song = feed.Arc?.SettingsSong;
        if (song?.Token != _genreToken) { _genreToken = song?.Token; _rememberGenre = false; }
        UpdateFeedback(running ? h : null, song);
        var key = running ? $"{System.Runtime.CompilerServices.RuntimeHelpers.GetHashCode(h)}|{i}|{_pinned is not null}|{note}|{song?.Deck}|{song?.Token}|{song?.GenreChoice}|{song?.LightingTemporary}|{song?.Error}" : "none";
        if (key == _shown && !force) return;
        _shown = key;
        _host.Rebuild(() => running ? Content(h!, i, note) : NoShow());
    }

    static FrameworkElement NoShow() =>
        UI.Unavailable("wand.and.stars", L("No Show Running"), L("The director's decisions appear here, phrase by phrase.")).Margin(0, 80, 0, 0);

    void Pin(int? i)
    {
        _pinned = i;
        Refresh(force: true);
    }

    FrameworkElement Content(Hello h, int i, string rulesNote)
    {
        var d = h.Phrases[i];
        var hasLasers = h.Fixtures.Any(f => f.Kind == FixtureKind.Laser);
        var hasGroups = d.Fields.ContainsKey("grouping") && h.Fixtures.Count(f => f.Kind == FixtureKind.Head) > 4
            || Editable(h, "grouping");
        var hasSmoke = h.Fixtures.Any(f => f.Kind == FixtureKind.Smoke);
        var hasWallCells = Director.ShowsWallCells(d, model.Feed.Arc);

        var back = UI.IconButton("chevron.left", "", () => Pin(Math.Max(0, i - 1))).Borderless().Disabled(i == 0);
        var forward = UI.IconButton("chevron.right", "", () => Pin(Math.Min(h.Phrases.Count - 1, i + 1))).Borderless().Disabled(i == h.Phrases.Count - 1);
        var title = UI.VStack(2,
            UI.Text(L("Phrase {0} of {1}", i + 1, h.Phrases.Count), Font.Headline).Center(),
            UI.Text($"{TimeString(d.Start)} – {TimeString(d.End)}", Font.Caption).Secondary().Center());
        title.Alignment = 0.5;
        var sections = new List<UIElement?>
        {
            Corrections(h, i),
            Director.Ambience(d) ? ShowUI.FormSection(null, UI.HStack(8, UI.Icon("moon.haze").Secondary(),
                UI.Text(L("Ambience: slow light, only the atmosphere from the music"), Font.Callout).Secondary().Wrap().Grow())) : null,
            ShowUI.FormSection(null,
                UI.HStack(back, title.Grow(), forward),
                _pinned is null ? null : UI.Button(L("Follow the Show"), () => Pin(null)).Align(HorizontalAlignment.Stretch)),
            ShowUI.FormSection(L("Moment"),
                ShowUI.Labeled(L("Section"), UI.HStack(6,
                    new Border { Width = 9, Height = 9, CornerRadius = new CornerRadius(4.5), Background = ShowUI.Section(d.Section) },
                    UI.Text(Capitalized(d.Source == "astra" ? d["role"] : d.Section)).Secondary(),
                    d.DropScore >= Timeline.DropScore ? UI.Icon("bolt.fill").Foreground(Tint.Yellow) : null,
                    Confidence(d, "section"))),
                ShowUI.Labeled(L("Intensity"), LiveValue(d, "intensity", IntensityPips.Build(d.Intensity))),
                ShowUI.Labeled(L("Palette"), UI.HStack(4, [
                    UI.Text(Capitalized(d.Palette)).Secondary(),
                    .. d.Swatches.Select(c => (UIElement)new Border
                    {
                        Width = 12, Height = 12, CornerRadius = new CornerRadius(3), Background = Tint.Brush(Tint.From(c)),
                    })])),
                Editable(h, "palette") ? Row(L("Live palette"), d, "palette") : null,
                Director.Brightness(d) is { } brightness ? ShowUI.Labeled(L("Brightness"), IntensityPips.Build(brightness, labelHidden: true)) : null,
                Director.Drop(d) is { } drop ? ShowUI.Labeled(L("Drop"), drop) : null,
                ShowUI.Labeled(L("Decided by"), Director.Source(d.Source))),
        };
        if (d.Source == "astra") return UI.VStack(16, [.. sections, .. Written(d)]).Padding(16, 14);
        sections.AddRange([
            ShowUI.FormSection(L("Pars"),
                Row(L("Between hits"), d, "par_base"),
                Row(L("On a hit"), d, "par_accent"),
                Row(L("A hit is"), d, "trigger")),
            ShowUI.FormSection(L("Moving Heads"),
                Row(L("Light"), d, "head_light"),
                Row(L("Path"), d, "movement"),
                Row(L("Formation"), d, "formation"),
                Row(L("Aim"), d, "aim"),
                Row(L("Colour"), d, "head_color"),
                Row(L("Beam"), d, "beam_fx"),
                Row(L("Gobos"), d, "gobo_style"),
                Editable(h, "zoom") ? Row(L("Zoom"), d, "zoom", value => SongLightingPanel.Display("zoom", value)) : null,
                Editable(h, "movement") && !Editable(h, "zoom")
                    ? UI.Text(L("Zoom controls require a moving head with a mapped Zoom channel in this rig."), Font.Caption).Secondary().Wrap() : null,
                Row(L("Dynamics"), d, "dynamics"),
                d.Fields.ContainsKey("move_clock") ? Row(L("Clock"), d, "move_clock", Director.Clock) : null,
                Director.Pace(d) is { } pace ? ShowUI.Labeled(L("Pace"), pace) : null,
                Director.Has(d, "head_trigger", "same") || Editable(h, "head_trigger")
                    ? Row(L("Pulses on"), d, "head_trigger") : null),
        ]);
        if (hasGroups)
            sections.Add(ShowUI.FormSection(L("Groups"),
                Row(L("Together"), d, "grouping"),
                Director.ShowsFeatured(d) || Editable(h, "featured") ? Row(L("Featured"), d, "featured") : null,
                d["grouping"] == "split" || Editable(h, "movement2") ? Row(L("Others' path"), d, "movement2") : null,
                d["grouping"] == "split" || Editable(h, "formation2") ? Row(L("Others' formation"), d, "formation2") : null,
                Row(L("Layering"), d, "layer_split"),
                Row(L("Base glow"), d, "base_glow")));
        if (hasLasers)
            sections.Add(ShowUI.FormSection(L("Lasers"),
                Row(L("Look"), d, "laser_look"),
                d["laser_look"] != "off" || Editable(h, "laser_move") ? Row(L("Movement"), d, "laser_move") : null,
                d["laser_look"] != "off" || Editable(h, "laser_color") ? Row(L("Colour"), d, "laser_color") : null));
        var sequence = Director.Has(d, "sequence", "");
        var special = Director.Has(d, "special", "off") || Editable(h, "special");
        if (sequence || hasWallCells || hasSmoke || special)
            sections.Add(ShowUI.FormSection(L("More"),
                sequence ? Row(L("Sequencing"), d, "sequence") : null,
                hasWallCells ? Row(L("Wall cells"), d, "wall_cells") : null,
                hasSmoke ? Row(L("Smoke"), d, "fog") : null,
                special ? Row(L("Special"), d, "special") : null));
        if (h.Screen)
            sections.Add(ShowUI.FormSection(L("LED Wall"), Row(L("Shows"), d, "screen")));
        if (Director.BestProbabilities(d) is { } probs)
            sections.Add(ShowUI.FormSection(L("How Sure: {0}", probs.Title), [.. probs.Values.Select(v => (UIElement)UI.HStack(8,
                UI.Text(v.Key.Replace('_', ' '), Font.Callout).Frame(width: 110),
                UI.Progress(v.P).Grow(),
                UI.Text(Num.Pct(v.P), Font.Callout).Secondary().Frame(width: 38).AlignRight()))]));
        else if (d.Source == "rules")
            sections.Add(ShowUI.FormSection(null, UI.Text(rulesNote, Font.Callout).Secondary().Wrap()));
        if (d.Prompt.Length > 0)
            sections.Add(ShowUI.FormSection(null, new Expander
            {
                Header = d.Source == "astra-director" ? L("What Astra heard") : L("What the AI was told"),
                Content = UI.Text(d.Prompt, Font.MonoCaption).Wrap().Selectable(),
                HorizontalAlignment = HorizontalAlignment.Stretch,
                HorizontalContentAlignment = HorizontalAlignment.Stretch,
            }));
        return UI.VStack(16, [.. sections]).Padding(16, 14);
    }

    /// A phrase GPT-6.3 Astra cut itself: what it hears there, why it plays this, and what plays.
    static UIElement[] Written(Decision d) =>
    [
        ShowUI.FormSection(L("Heard"),
            UI.Text(d["heard"]).Wrap().Selectable(),
            Director.Has(d, "why", "") ? UI.Text(d["why"], Font.Callout).Secondary().Wrap().Selectable() : null),
        ShowUI.FormSection(L("What plays"), [.. d.Rows.Select(r => (UIElement)ShowUI.Labeled(Director.Line(r.Name), UI.Text(r.Value).Secondary()))]),
    ];

    /// A decision's value, and how sure the director was of it.
    Stack Row(string title, Decision d, string key, Func<string, string>? label = null) =>
        ShowUI.Labeled(title, UI.HStack(6, LiveValue(d, key,
            UI.Text(label is null ? Director.Value(d, key) : label(d[key])).Secondary()), Confidence(d, key)));

    bool Scoped(Hello h) => model.Feed.Arc?.SettingsSong is { Token.Length: > 0, Timecode: false } song
        && song.Token == h.LiveToken && h.Written.Count == 0 && h.Program.Length == 0;

    bool Editable(Hello h, string field) => Scoped(h) && h.LightingFields.Any(f => f.Name == field);

    FrameworkElement BuildFeedback()
    {
        _feedbackInput = new TextBox
        {
            Header = L("Change the whole song"),
            PlaceholderText = L("Describe how you want the lighting to change"),
            AcceptsReturn = true, TextWrapping = TextWrapping.Wrap, MaxLength = 4000, MinHeight = 75,
        };
        _feedbackSend = UI.Button(L("Send feedback"), () =>
        {
            var song = FeedbackTarget();
            if (song is null || string.IsNullOrWhiteSpace(_feedbackInput.Text)) return;
            Send(new() { ["feedback"] = _feedbackInput.Text, ["load_generation"] = song.FeedbackGeneration }, song);
        });
        _feedbackRestore = UI.Button(L("Restore AI feedback"), () =>
        {
            var song = FeedbackTarget();
            if (song is null || !(song.FeedbackTemporary || song.FeedbackPending)) return;
            Send(new() { ["restore_feedback"] = true, ["load_generation"] = song.FeedbackGeneration }, song);
        });
        _feedbackSave = UI.Button(L("Save to show"), () =>
        {
            var song = FeedbackTarget();
            if (song?.FeedbackCanSave != true) return;
            Send(new() { ["save_feedback"] = true, ["load_generation"] = song.FeedbackGeneration }, song);
        });
        _feedbackBlocked = UI.Text(L("AI feedback is unavailable while this song is loaded on more than one deck."), Font.Caption).Secondary().Wrap();
        _feedbackPending = UI.HStack(8, UI.Spinner(16),
            UI.Text(L("Preparing the revised lighting…"), Font.Caption).Secondary().Wrap());
        _feedbackHost = ShowUI.FormSection(L("AI feedback"), _feedbackInput, _feedbackSend, _feedbackRestore, _feedbackSave,
            UI.VStack(6, _feedbackBlocked, _feedbackPending,
                UI.Text(L("Sends the current lighting and your feedback to the selected OpenAI or Ollama model. A network connection and the selected model are required; OpenAI requires an API key and may incur charges. Changes are temporary unless you save them to the show."), Font.Caption).Secondary().Wrap()))
            .Margin(16, 14, 16, 0);
        return _feedbackHost;
    }

    LiveSongSettings? FeedbackTarget()
    {
        var song = model.Feed.Arc?.SettingsSong;
        return model.Feed.State == FeedState.Connected && model.Feed.Hello is { } h && Scoped(h)
            && song is { FeedbackSupported: true, FeedbackBlocked: false, FeedbackGeneration.Length: > 0 }
            && song.Deck == _feedbackDeck && song.Token == _feedbackToken && song.FeedbackGeneration == _feedbackGeneration
            ? song : null;
    }

    void UpdateFeedback(Hello? h, LiveSongSettings? song)
    {
        if (song is { Token.Length: > 0 })
        {
            if (song.Deck != _feedbackDeck || song.Token != _feedbackToken)
            {
                _feedbackDeck = song.Deck;
                _feedbackToken = song.Token;
                _feedbackGeneration = null;
                _feedbackInput.Text = "";
            }
            if (song.FeedbackGeneration is { Length: > 0 } generation && generation != _feedbackGeneration)
            {
                _feedbackGeneration = generation;
                _feedbackInput.Text = "";
            }
        }
        var scoped = h is not null && Scoped(h) && song is { FeedbackGeneration.Length: > 0 };
        var blocked = scoped && song?.FeedbackBlocked == true;
        var supported = scoped && song?.FeedbackSupported == true && !blocked;
        var awaitingStatus = h is not null && _feedbackHost.Visibility == Visibility.Visible
            && _feedbackToken is { Length: > 0 } && _feedbackGeneration is { Length: > 0 }
            && h.LiveToken == _feedbackToken && h.Written.Count == 0 && h.Program.Length == 0
            && (song is null || song.Deck == _feedbackDeck && song.Token == _feedbackToken
                && string.IsNullOrEmpty(song.FeedbackGeneration));
        SetVisible(_feedbackHost, supported || blocked || awaitingStatus);
        SetVisible(_feedbackBlocked, blocked);
        SetVisible(_feedbackPending, scoped && song?.FeedbackPending == true);
        SetVisible(_feedbackSave, supported && song?.FeedbackCanSave == true);
        _feedbackSend.IsEnabled = supported && song?.FeedbackPending != true;
        _feedbackRestore.IsEnabled = supported && (song?.FeedbackTemporary == true || song?.FeedbackPending == true);
    }

    static void SetVisible(UIElement element, bool visible)
    {
        var next = visible ? Visibility.Visible : Visibility.Collapsed;
        if (element.Visibility == next) return;
        element.Visibility = next;
        (Microsoft.UI.Xaml.Media.VisualTreeHelper.GetParent(element) as UIElement)?.InvalidateMeasure();
    }

    void Send(Dictionary<string, object?> message, LiveSongSettings? song)
    {
        if (song is not { Token.Length: > 0 }) return;
        message["type"] = "director";
        message["deck"] = song.Deck;
        message["track"] = song.Track;
        message["token"] = song.Token;
        model.Feed.Send(message);
    }

    FrameworkElement LiveValue(Decision decision, string field, FrameworkElement value)
    {
        if (model.Feed.Hello is not { } h || !Editable(h, field)) return value;
        var song = model.Feed.Arc?.SettingsSong;
        var choices = h.LightingFields.First(f => f.Name == field).Choices;
        return UI.MenuButton(value, () => UI.Menu([
            UI.Item(L("Restore this live choice"), () => Send(new()
            {
                ["phrase"] = decision.Phrase, ["start"] = decision.Start, ["end"] = decision.End,
                ["field"] = field, ["value"] = null,
            }, song)),
            .. choices.Select(choice => UI.Choice(choice == "inherit" ? L("Inherit shared lighting")
                : field.EndsWith("__enabled", StringComparison.Ordinal) ? choice == "true" ? L("On") : L("Off")
                : field == "zoom" ? SongLightingPanel.Display(field, choice) : Capitalized(choice), "live-lighting",
                (field.Contains("__") ? RoleValue(decision, field) : decision[field]) == choice,
                () => Send(new()
                {
                    ["phrase"] = decision.Phrase, ["start"] = decision.Start, ["end"] = decision.End,
                    ["field"] = field, ["value"] = choice,
                }, song))),
        ]));
    }

    FrameworkElement Corrections(Hello h, int index)
    {
        var song = model.Feed.Arc?.SettingsSong;
        var remember = new CheckBox { Content = L("Remember genre for this song"), IsChecked = _rememberGenre };
        remember.Click += (_, _) => _rememberGenre = remember.IsChecked == true;
        var genre = UI.MenuButton(UI.Text(Capitalized(song?.GenreChoice ?? h.Genre)), () => UI.Menu([
            UI.Choice(L("Use saved or automatic genre"), "live-genre", song?.GenreChoice is null,
                () => Send(new() { ["genre"] = null, ["remember"] = _rememberGenre }, song)),
            .. h.Genres.Select(choice => UI.Choice(Capitalized(choice), "live-genre", choice == song?.GenreChoice,
                () => Send(new() { ["genre"] = choice, ["remember"] = _rememberGenre }, song))),
        ]));
        genre.IsEnabled = remember.IsEnabled = Scoped(h) && song?.Saved == false && h.Genres.Count > 0;
        genre.Tooltip(L("Correct this deck's genre temporarily, or remember it for future loads. Prepared shows keep their genre; edit it in Songs."));
        var restore = UI.Button(L("Restore live lighting"), () => Send(new() { ["restore"] = true }, song));
        restore.IsEnabled = Scoped(h) && song?.LightingTemporary == true;
        var decision = h.Phrases[index];
        var roles = SongLightingLayout.Arrange([.. h.LightingFields]).Where(group =>
            group.Fields.Any(field => field.Name.Contains("__"))).Select(group =>
            (UIElement)ShowUI.FormSection(group.Title, [.. group.Fields.Select(field =>
                (UIElement)ShowUI.Labeled(SongLightingPanel.FieldName(field.Name),
                    LiveValue(decision, field.Name, UI.Text(RoleCaption(decision, field.Name)))))]));
        return ShowUI.FormSection(L("Live corrections"),
            song is not null ? UI.Text(L("Deck {0}: {1}", song.Deck, song.Track), Font.Caption).Secondary().Wrap() : null,
            ShowUI.Labeled(L("Genre"), genre), remember, restore,
            UI.Text(L("Lighting changes are temporary for this load and take over as soon as they are ready. Shared choices affect roles that inherit them. Saved shows are never overwritten."), Font.Caption).Secondary().Wrap(),
            string.IsNullOrEmpty(song?.Error) ? null : UI.Text(song.Error, Font.Caption).Foreground(Tint.Orange).Wrap(),
            h.LightingFields.Any(f => f.Name.Contains("__")) ? new Expander
            {
                Header = L("Fixture role lighting"), Content = UI.VStack(8, [.. roles]),
                HorizontalAlignment = HorizontalAlignment.Stretch, HorizontalContentAlignment = HorizontalAlignment.Stretch,
            } : null);
    }

    static string RoleValue(Decision decision, string field)
    {
        var parts = field.Split("__", StringSplitOptions.None);
        var value = decision.Fields.GetValueOrDefault("role_looks")?.Object?.GetValueOrDefault(parts[0])?.Object?
            .GetValueOrDefault(parts[1]);
        return value?.Bool is { } on ? on ? "true" : "false" : value?.Text ?? "inherit";
    }

    static string RoleCaption(Decision decision, string field)
    {
        var value = RoleValue(decision, field);
        return value == "inherit" ? L("Inherit shared lighting")
            : field.EndsWith("__enabled", StringComparison.Ordinal) ? value == "true" ? L("On") : L("Off")
            : Capitalized(value);
    }

    static FrameworkElement? Confidence(Decision d, string key)
    {
        if (!d.Confidence.TryGetValue(key, out var v)) return null;
        var tone = Director.Confidence(v);
        return ShowUI.Capsule(UI.Text(Num.Pct(v), Font.Caption2).Foreground(ShowUI.Brush(tone)), ShowUI.Brush(tone, 0.18), 5, 1);
    }
}
