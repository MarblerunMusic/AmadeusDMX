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

        public void Enable(bool enabled)
        {
            foreach (var control in new[] { _intensity, _movement, _sequencing, _ambience })
                control.IsEnabled = enabled;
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
        var versions = new ComboBox
        {
            ItemsSource = new[] { L("Regular show"), L("Timecode show"), L("Both regular and timecode shows") },
            SelectedIndex = saved is { Regular: false, Timecode: true } ? 1 : saved?.Timecode == true ? 2 : 0,
        };
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(versions, L("Show versions"));
        var blank = new CheckBox { Content = L("Start with blank lighting choices") }
            .Tooltip(L("Create a manual draft using offline rules underneath. Blank fields use rules temporarily during playback."));
        var replacement = UI.Text(summary is null
            ? L("Regular or Both replaces the entire regular show, including manual lighting. Timecode only leaves it unchanged. Selected timecode shows may be replaced.")
            : L("Regular or Both replaces existing regular shows in this selection, including manual lighting. Timecode only leaves them unchanged. Selected timecode shows may be replaced."), Font.Callout).Wrap();
        blank.Checked += (_, _) => { director.IsEnabled = false; model.IsEnabled = false; };
        blank.Unchecked += (_, _) => { director.IsEnabled = true; model.IsEnabled = true; };
        void UpdateMode()
        {
            var regular = versions.SelectedIndex != 1;
            blank.IsEnabled = regular;
            if (!regular) blank.IsChecked = false;
            director.IsEnabled = regular && blank.IsChecked != true;
            model.IsEnabled = director.IsEnabled;
            controls.Enable(regular);
            replacement.Visible(existing > 0 || versions.SelectedIndex > 0);
        }
        versions.SelectionChanged += (_, _) => UpdateMode();
        UpdateMode();
        var content = UI.VStack(8,
            UI.Text(L("Set and rig: {0}", rigLabel), Font.Callout).Wrap(),
            UI.Text(L("Choose a director to prepare this song's saved show. Rules work offline; OpenAI needs a key and connection and may incur API charges. Ollama needs a running local model."), Font.Callout).Wrap(),
            UI.Text(summary is null ? L("Once started, generation finishes before you can leave or start a show.")
                : L("You can stop between songs; a song already generating finishes before stopping."), Font.Caption).Secondary().Wrap(),
            UI.HStack(8, UI.Text(L("Director")).Grow(), director), model,
            UI.HStack(8, UI.Text(L("Show versions")).Grow(), versions),
            UI.Text(L("Timecode uses its own lighting program. Director, lighting settings and blank choices apply only to the regular show."), Font.Caption).Secondary().Wrap(),
            controls.Content, blank, replacement);
        if (summary is not null) content.Children.Add(UI.Text(summary, Font.Caption).Wrap());
        var answer = await Dialogs.Show(new ContentDialog
        {
            XamlRoot = root, Title = L("Generate lighting"), Content = content,
            PrimaryButtonText = L("Generate"),
            CloseButtonText = L("Cancel"), DefaultButton = ContentDialogButton.Close,
        });
        if (answer != ContentDialogResult.Primary) return null;
        if (versions.SelectedIndex is < 0 or > 2 || director.SelectedIndex is < 0 or > 3
            || versions.SelectedIndex != 1 && blank.IsChecked != true
                && director.SelectedIndex == 3 && string.IsNullOrWhiteSpace(model.Text))
            throw new InvalidOperationException(L("Choose valid lighting settings."));
        return controls.Read() with
        {
            Regular = versions.SelectedIndex != 1,
            Timecode = versions.SelectedIndex != 0,
            Blank = blank.IsChecked == true,
            Director = versions.SelectedIndex == 1 ? "set" : blank.IsChecked == true ? "rules"
                : director.SelectedIndex == 3 ? "ollama:" + model.Text.Trim()
                : new[] { "set", "rules", "openai" }[director.SelectedIndex],
        };
    }
}
