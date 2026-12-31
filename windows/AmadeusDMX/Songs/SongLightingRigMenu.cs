namespace AmadeusDMX;

sealed class SongLightingRigMenu(AppModel model, Func<SongLightingSelection, bool> canChoose)
{
    public FrameworkElement Build()
    {
        var button = UI.MenuButton(new Border(), () =>
        {
            var current = model.SongLightingTarget.Selection;
            var items = model.Combinations.Select(combination =>
            {
                var selection = new SongLightingSelection(combination.Rig, combination.Set);
                var item = UI.Choice(combination.Label, "song-lighting-rig", selection == current,
                    () => model.SongLightingTarget.Choose(selection));
                item.IsEnabled = canChoose(selection);
                return (MenuFlyoutItemBase)item;
            }).ToArray();
            return UI.Menu(items.Length == 0 ? [UI.Note(L("No set is placed on a rig yet"))] : items);
        });
        Microsoft.UI.Xaml.Automation.AutomationProperties.SetName(button, L("Song lighting set and rig"));
        button.Tooltip(L("Choose the set and rig whose saved lighting you edit. This does not change the active show. Changing the Show selection updates this choice. Save or discard lighting edits before switching."));
        void Refresh()
        {
            var selection = model.SongLightingTarget.Selection;
            var label = selection.Set.Length == 0 || selection.Rig.Length == 0
                ? L("No Combination") : L("{0} on {1}", selection.Set, selection.Rig);
            button.Content = UI.Text(L("Editing lighting: {0}", label));
        }
        button.Bind(model, nameof(AppModel.Combinations), _ => Refresh());
        return button.Bind(model.SongLightingTarget, nameof(SongLightingTarget.Selection), _ => Refresh());
    }
}
