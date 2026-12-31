namespace AmadeusDMX;

public static class Os2lSettingsSheet
{
    public static async void Open(StageSettings stage, FrameworkElement owner)
    {
        if (owner.XamlRoot is not { } root) return;
        var direct = new CheckBox { Content = L("Use direct address instead of automatic discovery"), IsChecked = stage.Os2lDirect };
        var address = new TextBox { Header = L("Local listening IP address"), Text = stage.Os2lAddress };
        var port = new TextBox { Header = L("Listening port"), Text = stage.Os2lPort };
        var error = UI.Text("", Font.Caption).Wrap();
        var content = UI.VStack(10, direct, address, port,
            UI.Text(L("Use 127.0.0.1 for a splitter on this computer. Use a local network address for another computer."), Font.Caption).Wrap(),
            UI.Text(L("OS2L is unauthenticated. Anyone who can reach this address can change the LED wall."), Font.Caption).Wrap(), error);
        var dialog = new ContentDialog
        {
            XamlRoot = root,
            Title = L("OS2L connection settings"),
            Content = content,
            PrimaryButtonText = L("Apply"),
            CloseButtonText = L("Cancel"),
        };
        dialog.PrimaryButtonClick += (_, e) =>
        {
            if (!stage.ConfigureOs2l(direct.IsChecked == true, address.Text, port.Text, out var message))
            {
                error.Text = message;
                e.Cancel = true;
            }
        };
        await Dialogs.Show(dialog);
    }
}
