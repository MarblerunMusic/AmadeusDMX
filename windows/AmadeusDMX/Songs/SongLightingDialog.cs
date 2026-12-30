namespace AmadeusDMX;

static class SongLightingDialog
{
    public static async Task<SongLightingSettings?> Show(
        XamlRoot root, string rigLabel, int existing, SongLightingSettings? saved = null, string? summary = null)
    {
        var intensity = new ComboBox { ItemsSource = new[] { "1", "2", "3", "4", "5" },
            SelectedIndex = (saved?.Intensity ?? 2) - 1 };
        var movement = new ComboBox { ItemsSource = new[] { L("Auto"), L("Flowing"), L("Beat") },
            SelectedIndex = saved?.Movement switch { "flowing" => 1, "beat" => 2, _ => 0 } };
        var sequencing = new ComboBox { ItemsSource = new[] { L("Auto"), L("Boost") },
            SelectedIndex = saved?.Sequencing == "boost" ? 1 : 0 };
        var ambience = new ComboBox { ItemsSource = new[] { L("Off"), L("On") },
            SelectedIndex = saved?.Ambience == "on" ? 1 : 0 };
        var timecode = new CheckBox { Content = L("Also make a timecode show") };
        var content = UI.VStack(8,
            UI.Text(L("Set and rig: {0}", rigLabel), Font.Callout).Wrap(),
            UI.Text(L("This prepares the show with the set's director, ready to play without any more processing."), Font.Callout).Wrap(),
            UI.Text(summary is null ? L("Once started, generation finishes before you can leave or start a show.")
                : L("You can stop between songs; a song already generating finishes before stopping."), Font.Caption).Secondary().Wrap(),
            UI.HStack(8, UI.Text(L("Intensity")).Grow(), intensity),
            UI.HStack(8, UI.Text(L("Movement")).Grow(), movement),
            UI.HStack(8, UI.Text(L("Sequencing")).Grow(), sequencing),
            UI.HStack(8, UI.Text(L("Ambience")).Grow(), ambience),
            timecode);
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
        if (intensity.SelectedIndex is < 0 or > 4 || movement.SelectedIndex is < 0 or > 2
            || sequencing.SelectedIndex is < 0 or > 1 || ambience.SelectedIndex is < 0 or > 1)
            throw new InvalidOperationException(L("Choose valid lighting settings."));
        return new SongLightingSettings(intensity.SelectedIndex + 1,
            new[] { "auto", "flowing", "beat" }[movement.SelectedIndex],
            new[] { "auto", "boost" }[sequencing.SelectedIndex],
            new[] { "off", "on" }[ambience.SelectedIndex]) { Timecode = timecode.IsChecked == true };
    }
}
