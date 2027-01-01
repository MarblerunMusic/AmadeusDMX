using Microsoft.UI.Text;
using Microsoft.UI.Xaml.Input;

namespace AmadeusDMX;

public sealed class RoomPanel(AppModel model)
{
    readonly Stack _body = UI.VStack(8);
    readonly List<Action<RoomLightStatus>> _updates = [];
    string _shape = "";

    public FrameworkElement Build()
    {
        _body.Bind(model.Feed, nameof(LiveFeed.Arc), _ => Refresh());
        _body.Bind(model, [nameof(AppModel.CurrentRoom), nameof(AppModel.PersistentOutput)], _ => Refresh());
        Refresh();
        return _body;
    }

    void Refresh()
    {
        var room = model.CurrentRoom;
        var shape = room is null ? "none" : string.Join("|", room.Fixtures.Select(f => $"{f.Id}:{f.Valid}"));
        if (shape != _shape)
        {
            _shape = shape;
            _body.Children.Clear();
            _updates.Clear();
            if (room is not null && room.Fixtures.Count > 0) BuildControls(room);
        }
        if (room is not null)
            foreach (var update in _updates) update(room);
    }

    void BuildControls(RoomLightStatus room)
    {
        _body.Children.Add(UI.Text(L("Room lights in the active show"), Font.Subheadline).Bold());
        _body.Children.Add(UI.Text(L("Room lights keep their manual look during Show Blackout."))
            .Secondary().Wrap());
        var fadeDraft = new KnobDraft();
        var fade = UI.Slider(2, 0, 30, value =>
        {
            fadeDraft.Move(value);
            model.SendRoom(ArcMessage.Room(null, "fade_seconds", value));
        }).Grow();
        var ended = new PointerEventHandler((_, _) => fadeDraft.End());
        fade.AddHandler(UIElement.PointerCaptureLostEvent, ended, true);
        fade.AddHandler(UIElement.PointerReleasedEvent, ended, true);
        fade.LostFocus += (_, _) => fadeDraft.End();
        var fadeLabel = UI.Text("", Font.Caption).Secondary().Frame(width: 45);
        _updates.Add(status =>
        {
            var value = fadeDraft.Shown(status.FadeSeconds);
            if (fadeDraft.Draft is null) fade.SetValueQuietly(value);
            fadeLabel.Text = L("{0} s", Math.Round(value, 1));
        });
        _body.Children.Add(UI.HStack(8, UI.Text(L("Fade time"), Font.Callout).Frame(width: 80), fade, fadeLabel));
        _body.Children.Add(Fields(null));
        foreach (var fixture in room.Fixtures)
        {
            UIElement content = fixture.Valid ? Fields(fixture.Id)
                : UI.Text(L("This Room fixture is incompatible or has invalid settings and remains dark."))
                    .Foreground(Tint.Orange).Wrap();
            _body.Children.Add(new Expander { Header = fixture.Id, Content = content });
        }
    }

    FrameworkElement Fields(string? id)
    {
        var items = UI.VStack(4,
            Slider(L("Brightness"), id, -1),
            Slider(L("Red"), id, 0),
            Slider(L("Green"), id, 1),
            Slider(L("Blue"), id, 2));
        if (id is not null)
            items.Children.Add(UI.Button(L("Use shared Room settings"), () =>
                model.SendRoom(ArcMessage.RoomReset(id))).Small());
        return items;
    }

    FrameworkElement Slider(string title, string? id, int component)
    {
        var draft = new KnobDraft();
        double Value(RoomLightStatus room)
        {
            var fixture = id is null ? null : room.Fixtures.FirstOrDefault(f => f.Id == id);
            if (component < 0) return fixture?.Brightness ?? room.Shared.Brightness;
            var color = fixture?.Color ?? room.Shared.Color;
            return component switch { 0 => color.X, 1 => color.Y, _ => color.Z };
        }
        var slider = UI.Slider(0, 0, 1, value =>
        {
            draft.Move(value);
            if (model.CurrentRoom is not { } current) return;
            if (component < 0) model.SendRoom(ArcMessage.Room(id, "brightness", value));
            else
            {
                var fixture = id is null ? null : current.Fixtures.FirstOrDefault(f => f.Id == id);
                var color = fixture?.Color ?? current.Shared.Color;
                var rgb = new[] { color.X, color.Y, color.Z };
                rgb[component] = value;
                model.SendRoom(ArcMessage.Room(id, "color", rgb));
            }
        }).Grow();
        var ended = new PointerEventHandler((_, _) => draft.End());
        slider.AddHandler(UIElement.PointerCaptureLostEvent, ended, true);
        slider.AddHandler(UIElement.PointerReleasedEvent, ended, true);
        slider.LostFocus += (_, _) => draft.End();
        var label = UI.Text("", Font.Caption).Secondary().Frame(width: 34);
        _updates.Add(room =>
        {
            var value = draft.Shown(Value(room));
            if (draft.Draft is null) slider.SetValueQuietly(value);
            label.Text = $"{Math.Round(value * 100)}%";
        });
        return UI.HStack(8, UI.Text(title, Font.Callout).Frame(width: 80), slider, label);
    }
}
