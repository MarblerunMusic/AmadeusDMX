// Perform Only: what the operator needs at a glance, big, instead of the 3D stage.
using Microsoft.UI.Text;
using Microsoft.UI.Xaml.Media;

namespace AmadeusDMX;

/// Perform Only: what the operator needs at a glance, big, instead of the 3D stage.
public sealed class PerformBoard(AppModel model, StageSettings stage)
{
    static readonly FontFamily Rounded = new("Segoe UI Variable Display, Segoe UI");

    public FrameworkElement Build()
    {
        var live = UI.Live(model, Content, nameof(AppModel.ShowState), nameof(AppModel.Mode))
            .Bind(model.Feed, [nameof(LiveFeed.Hello), nameof(LiveFeed.Phrase)], c => c.Rebuild(Content));
        var scenes = UI.MenuButton(UI.Label("tv", L("LED Wall Scene")), () => UI.Menu([.. StageSettings.WallScenes.Select(s =>
            (MenuFlyoutItemBase)UI.Choice(s.Title, "wall", stage.WallScene == s.RawValue, () => stage.WallScene = s.RawValue, s.Symbol))]));
        var autoReturn = UI.Check(L("Return to director at next phrase"), stage.WallAutoReturn, v => stage.WallAutoReturn = v)
            .Bind(stage, nameof(StageSettings.WallAutoReturn), c => c.IsChecked = stage.WallAutoReturn);
        var os2l = UI.Check(L("Enable VirtualDJ OS2L control"), stage.Os2lEnabled, v => stage.Os2lEnabled = v)
            .Tooltip(L("Anyone on the local network can trigger LED wall scenes while enabled."))
            .Bind(stage, nameof(StageSettings.Os2lEnabled), c => c.IsChecked = stage.Os2lEnabled);
        var status = UI.Text(stage.Os2lStatus, Font.Caption).Secondary()
            .Bind(stage, nameof(StageSettings.Os2lStatus), t => t.Text = stage.Os2lStatus);
        var os2lSettings = new Button { Content = L("OS2L connection settings…") };
        os2lSettings.Click += (_, _) => Os2lSettingsSheet.Open(stage, os2lSettings);
        var wallControls = UI.VStack(8, scenes, autoReturn, os2l, status, os2lSettings)
            .Bind(model, nameof(AppModel.Mode), e => e.Visible(model.Mode == ShowMode.LedWall || model.WallOutput.Settings.On))
            .Bind(model.WallOutput, nameof(WallOutputController.Settings), e => e.Visible(model.Mode == ShowMode.LedWall || model.WallOutput.Settings.On));
        var output = UI.Button(L("LED Wall Output…"), () => LEDWallOutputWindow.Open(model), "tv")
            .Bind(model, nameof(AppModel.Mode), b => b.Visible(model.Mode == ShowMode.LedWall));
        var problem = UI.Text("", Font.Callout).Wrap().Bind(model.WallOutput, nameof(WallOutputController.Problem), t =>
        {
            t.Text = model.WallOutput.Problem ?? "";
            t.Visible(model.Mode == ShowMode.LedWall && model.WallOutput.Problem is not null);
        }).Bind(model, nameof(AppModel.Mode), t => t.Visible(model.Mode == ShowMode.LedWall && model.WallOutput.Problem is not null));
        var lightOutput = UI.HStack(8, UI.Icon("cable.connector"), UI.Text("", Font.Callout)
            .Bind(model, nameof(AppModel.CurrentSet), t => t.Text = NowPlaying.Output(model.CurrentSet)))
            .Secondary().Font(Font.Callout).Margin(0, 10, 0, 0)
            .Bind(model, nameof(AppModel.Mode), e => e.Visible(model.Mode != ShowMode.LedWall));
        var stack = UI.VStack(14, live, wallControls, output, problem, lightOutput,
            UI.Button(L("Show the Stage"), () => model.SetMode(ShowMode.Both)).Tooltip(L("Perform + Visualise: the 3D stage alongside the lights"))).Padding(40);
        stack.Alignment = 0.5;
        stack.HorizontalAlignment = HorizontalAlignment.Center;
        stack.VerticalAlignment = VerticalAlignment.Center;
        var board = new Grid { Background = Theme.Brush("SolidBackgroundFillColorTertiaryBrush") };  // the Mac's under-page colour
        board.Children.Add(stack);
        return board;
    }

    UIElement Content()
    {
        var feed = model.Feed;
        var rows = new List<UIElement?>();
        if (feed.Hello is { } h && model.ShowState.IsActive && NowPlaying.At(h, feed.Phrase) is { } d)
        {
            var section = UI.Text(d.Section.ToUpperInvariant()).Foreground(ShowUI.Section(d.Section)).Center();
            section.FontSize = 72;
            section.FontWeight = FontWeights.Black;
            section.FontFamily = Rounded;
            rows.Add(section);
            var pips = IntensityPips.Build(d.Intensity);
            pips.RenderTransformOrigin = new Windows.Foundation.Point(0.5, 0.5);
            pips.RenderTransform = new ScaleTransform { ScaleX = 1.6, ScaleY = 1.6 };  // drawn bigger, laid out as it is
            pips.Margin = new Thickness(0, 0, 0, 6);
            rows.Add(pips);
            if (NowPlaying.At(h, feed.Phrase + 1) is { } next)
                rows.Add(UI.Text("", Font.Title2).Secondary().Center()
                    .Bind(feed, nameof(LiveFeed.Time), t => t.Text = NowPlaying.NextLine(next, feed.Time)));
        }
        else
        {
            rows.Add(UI.Icon(model.Mode.Symbol(), 44).Secondary());
            rows.Add(UI.Text(model.Mode.Title(), Font.Title).Bold().Center());
            rows.Add(UI.Text(model.Mode.Detail()).Secondary().Center().Wrap());
        }
        var stack = UI.VStack(14, [.. rows]);
        stack.Alignment = 0.5;
        return stack;
    }
}
