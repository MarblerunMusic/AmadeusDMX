namespace AmadeusDMX;

static class SongLightingDialog
{
    sealed class Controls
    {
        readonly ComboBox _intensity, _movement, _sequencing, _ambience;
        public Stack Content { get; }

        public Controls(SongLightingSettings? saved, bool fill = false)
        {
            _intensity = new ComboBox { ItemsSource = new[] { "1", "2", "3", "4", "5" },
                SelectedIndex = (saved?.Intensity ?? 2) - 1 };
            _movement = new ComboBox { ItemsSource = new[] { L("Auto"), L("Flowing"), L("Beat") },
                SelectedIndex = saved?.Movement switch { "flowing" => 1, "beat" => 2, _ => 0 } };
            _sequencing = new ComboBox { ItemsSource = new[] { L("Auto"), L("Boost") },
                SelectedIndex = saved?.Sequencing == "boost" ? 1 : 0 };
            _ambience = new ComboBox { ItemsSource = new[] { L("Off"), L("On") },
                SelectedIndex = !fill && saved?.Ambience == "on" ? 1 : 0, IsEnabled = !fill };
            Content = UI.VStack(8,
                UI.HStack(8, UI.Text(L("Intensity")).Grow(), _intensity),
                UI.HStack(8, UI.Text(L("Movement")).Grow(), _movement),
                UI.HStack(8, UI.Text(L("Sequencing")).Grow(), _sequencing));
            Content.Children.Add(UI.HStack(8, UI.Text(L("Ambience")).Grow(), _ambience));
            if (fill) _ambience.Tooltip(L("Changing Ambience requires regeneration."));
        }

        public SongLightingSettings Read()
        {
            if (_intensity.SelectedIndex is < 0 or > 4 || _movement.SelectedIndex is < 0 or > 2
                || _sequencing.SelectedIndex is < 0 or > 1 || _ambience.SelectedIndex is < 0 or > 1)
                throw new InvalidOperationException(L("Choose valid lighting settings."));
            return new SongLightingSettings(_intensity.SelectedIndex + 1,
                new[] { "auto", "flowing", "beat" }[_movement.SelectedIndex],
                new[] { "auto", "boost" }[_sequencing.SelectedIndex],
                new[] { "off", "on" }[_ambience.SelectedIndex]);
        }
    }

    public static async Task<(SongLightingSettings Settings, bool Regenerate)?> ChooseSettings(
        XamlRoot root, SongLightingSettings saved, bool fill)
    {
        var controls = new Controls(saved, fill);
        var content = UI.VStack(8,
            UI.Text(fill ? L("Fill settings affect only the selected fields and do not change the saved show's settings.")
                : L("Keep lighting saves these settings without replacing your current choices. Regenerate replaces the entire show, including manual lighting."), Font.Callout).Wrap(),
            controls.Content);
        if (!fill)
            content.Children.Add(UI.Text(L("Changing Ambience requires regeneration."), Font.Caption).Secondary().Wrap());
        var answer = await Dialogs.Show(new ContentDialog
        {
            XamlRoot = root, Title = fill ? L("Fill settings") : L("Saved show settings"),
            Content = content, PrimaryButtonText = fill ? L("Use settings") : L("Keep lighting"),
            SecondaryButtonText = fill ? "" : L("Regenerate"), CloseButtonText = L("Cancel"),
            DefaultButton = ContentDialogButton.Close,
        });
        return answer == ContentDialogResult.None ? null : (controls.Read(), answer == ContentDialogResult.Secondary);
    }

    public static async Task<SongLightingSettings?> Show(
        XamlRoot root, string rigLabel, int existing, SongLightingSettings? saved = null, string? summary = null)
    {
        var controls = new Controls(saved);
        var director = new ComboBox { ItemsSource = new[] { L("Set's director"), L("Rules"), "OpenAI", "Ollama" },
            SelectedIndex = saved?.Director switch { "rules" => 1, "openai" => 2, { } value when value.StartsWith("ollama:") => 3, _ => 0 } };
        var model = new TextBox { Header = L("Ollama model"), Text = saved?.Director.StartsWith("ollama:") == true
            ? saved.Director["ollama:".Length..] : "nimble" };
        model.Visible(director.SelectedIndex == 3);
        director.SelectionChanged += (_, _) => model.Visible(director.SelectedIndex == 3);
        var timecode = new CheckBox { Content = L("Also make a timecode show") };
        var blank = new CheckBox { Content = L("Start with blank lighting choices") }
            .Tooltip(L("Create a manual draft using offline rules underneath. Blank fields use rules temporarily during playback."));
        blank.Checked += (_, _) => { director.IsEnabled = false; model.IsEnabled = false; };
        blank.Unchecked += (_, _) => { director.IsEnabled = true; model.IsEnabled = true; };
        var content = UI.VStack(8,
            UI.Text(L("Set and rig: {0}", rigLabel), Font.Callout).Wrap(),
            UI.Text(L("Choose a director to prepare this song's saved show. Rules work offline; OpenAI needs a key and connection and may incur API charges. Ollama needs a running local model."), Font.Callout).Wrap(),
            UI.Text(summary is null ? L("Once started, generation finishes before you can leave or start a show.")
                : L("You can stop between songs; a song already generating finishes before stopping."), Font.Caption).Secondary().Wrap(),
            UI.HStack(8, UI.Text(L("Director")).Grow(), director), model,
            controls.Content,
            blank, timecode);
        if (summary is not null) content.Children.Add(UI.Text(summary, Font.Caption).Wrap());
        if (existing > 0)
            content.Children.Add(UI.Text(summary is null
                ? L("Generating again replaces the entire saved lighting show, including manual lighting.")
                : L("Generating replaces all existing shows in this selection, including manual lighting."), Font.Callout).Wrap());
        var answer = await Dialogs.Show(new ContentDialog
        {
            XamlRoot = root, Title = L("Generate lighting"), Content = content,
            PrimaryButtonText = existing == 0 ? L("Generate") : summary is null ? L("Replace show") : L("Replace shows"),
            CloseButtonText = L("Cancel"), DefaultButton = ContentDialogButton.Close,
        });
        if (answer != ContentDialogResult.Primary) return null;
        if (director.SelectedIndex is < 0 or > 3
            || blank.IsChecked != true && director.SelectedIndex == 3 && string.IsNullOrWhiteSpace(model.Text))
            throw new InvalidOperationException(L("Choose valid lighting settings."));
        return controls.Read() with
        {
            Timecode = timecode.IsChecked == true,
            Blank = blank.IsChecked == true,
            Director = blank.IsChecked == true ? "rules" : director.SelectedIndex == 3 ? "ollama:" + model.Text.Trim()
                : new[] { "set", "rules", "openai" }[director.SelectedIndex],
        };
    }
}
