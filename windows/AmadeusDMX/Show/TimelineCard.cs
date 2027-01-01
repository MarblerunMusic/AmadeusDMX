// The track as a timeline: the director's sections over the energy curve, with the playhead.
using Microsoft.UI.Xaml.Media;
using Microsoft.UI.Xaml.Shapes;
using Windows.Foundation;

namespace AmadeusDMX;

public sealed class TimelineCard(AppModel model, Hello hello)
{
    int? _hover;
    TimelineMoment? _hoverMoment;
    bool? _momentsEnabled;
    readonly Canvas _canvas = new() { Height = 54, Background = new SolidColorBrush(Microsoft.UI.Colors.Transparent) };  // a background: it takes the pointer
    readonly Rectangle _playhead = new() { Width = 2, Height = 54, IsHitTestVisible = false };
    readonly TranslateTransform _playheadAt = new();
    readonly Stack _header = UI.HStack();

    public FrameworkElement Build()
    {
        _playhead.Fill = ShowUI.Ink(1);
        _playhead.RenderTransform = _playheadAt;
        _canvas.SizeChanged += (_, _) => { Draw(); MovePlayhead(); };
        _canvas.PointerMoved += (_, e) =>
        {
            var point = e.GetCurrentPoint(_canvas).Position;
            var moment = point.Y <= 14 ? Timeline.Moments(hello, _canvas.ActualWidth)
                .Where(m => Math.Abs(m.X - point.X) <= 6).OrderBy(m => Math.Abs(m.X - point.X))
                .Select(m => m.Moment).FirstOrDefault() : null;
            var t = Timeline.Time(point.X, _canvas.ActualWidth, hello.Duration);
            var i = hello.PhraseIndex(t);
            if (i != _hover || moment != _hoverMoment) { _hover = i; _hoverMoment = moment; Header(); }
        };
        _canvas.PointerExited += (_, _) => { _hover = null; _hoverMoment = null; Header(); };
        _canvas.Tapped += (_, e) =>
        {
            if (model.PlayingFile is null) return;
            model.JumpTo(Timeline.Time(e.GetPosition(_canvas).X, _canvas.ActualWidth, hello.Duration));
        };
        // the phrase playing is drawn brighter; only the playhead moves with the time (the drawing stays put)
        _canvas.Bind(model.Feed, nameof(LiveFeed.Phrase), _ => Draw());
        _canvas.Bind(model.Feed, nameof(LiveFeed.Arc), _ =>
        {
            var enabled = model.Feed.Arc?.SpecialMoments != false;
            if (_momentsEnabled != enabled) { _momentsEnabled = enabled; Draw(); }
        });
        _playhead.Bind(model.Feed, nameof(LiveFeed.Time), _ => MovePlayhead());
        _header.Bind(model, nameof(AppModel.PlayingFile), _ => Header());
        var card = UI.VStack(6, _header, _canvas);
        return ShowUI.Glass(card, padding: 12).Grow();
    }

    void Header()
    {
        _header.Children.Clear();
        if (_hoverMoment is { } moment)
            _header.Children.Add(UI.Text(L("{0} · {1}", Formatting.TimeString(moment.Time), MomentName(moment.Kind)), Font.Caption).Secondary());
        else if (_hover is { } i && i >= 0 && i < hello.Phrases.Count)
            _header.Children.Add(UI.Text(Timeline.Describe(hello.Phrases[i]), Font.Caption).Secondary().Lines(1));
        else
        {
            _header.Children.Add(UI.Text(L("Timeline"), Font.Caption).Bold().Secondary());
            if (model.PlayingFile is not null) _header.Children.Add(UI.Text(L("· click to jump"), Font.Caption).Foreground(ShowUI.Tertiary));
        }
        _header.Children.Add(UI.Spacer());
    }

    void MovePlayhead() => _playheadAt.X = Timeline.PlayheadX(model.Feed.Time, hello.Duration, _canvas.ActualWidth);

    static string MomentName(string kind) => kind switch
    {
        "hit" => L("Hit"),
        "prechorus_drop" => L("Pre-chorus drop"),
        "final_hit_fade" => L("Final hit and fade"),
        "hard_transition" => L("Hard transition"),
        _ => L("Special moment"),
    };

    static Windows.UI.Color MomentColor(string kind) => kind switch
    {
        "hit" => Tint.Orange,
        "prechorus_drop" => Tint.Blue,
        "final_hit_fade" => Tint.Red,
        "hard_transition" => Tint.Purple,
        _ => Tint.Gray,
    };

    void Draw()
    {
        double w = _canvas.ActualWidth, h = _canvas.Height;
        _canvas.Children.Clear();
        if (w <= 0) return;
        const double bar = Timeline.BarHeight;
        // song sections, coloured; the director's phrases within one are only faint lines
        for (var first = 0; first < hello.Phrases.Count;)
        {
            var last = first;
            while (last + 1 < hello.Phrases.Count && hello.Phrases[last + 1].Section == hello.Phrases[first].Section
                   && !hello.Phrases[last + 1].Fields.ContainsKey("section_start")) last++;
            var (x, _) = Timeline.Bar(hello.Phrases[first], hello, w);
            var (lastX, lastWidth) = Timeline.Bar(hello.Phrases[last], hello, w);
            var playing = model.Feed.Phrase >= first && model.Feed.Phrase <= last;
            var r = new Rectangle
            {
                Width = Math.Max(0, lastX + lastWidth - x), Height = bar, RadiusX = 3, RadiusY = 3,
                Fill = ShowUI.Section(hello.Phrases[first].Section, playing ? 1 : 0.7), IsHitTestVisible = false,
            };
            Canvas.SetLeft(r, x);
            Canvas.SetTop(r, h - bar);
            _canvas.Children.Add(r);
            for (var i = first + 1; i <= last; i++)
            {
                var divider = new Rectangle { Width = 1, Height = bar / 2, Fill = ShowUI.Ink(0.3), IsHitTestVisible = false };
                Canvas.SetLeft(divider, Timeline.Bar(hello.Phrases[i], hello, w).Item1);
                Canvas.SetTop(divider, h - bar / 2);
                _canvas.Children.Add(divider);
            }
            first = last + 1;
        }
        // loudness
        var pts = Timeline.Energy(hello.Energy, w, h);
        if (pts.Count > 0)
        {
            var points = new PointCollection();
            foreach (var (x, y) in pts) points.Add(new Point(x, y));
            _canvas.Children.Add(new Polygon { Points = points, Fill = ShowUI.Ink(0.13), IsHitTestVisible = false });
            var outline = new PointCollection();
            foreach (var (x, y) in pts) outline.Add(new Point(x, y));
            _canvas.Children.Add(new Polyline { Points = outline, Stroke = ShowUI.Ink(0.45), StrokeThickness = 1, IsHitTestVisible = false });
        }
        // drops
        foreach (var d in Timeline.Drops(hello))
        {
            var r = new Rectangle { Width = 1.5, Height = h - bar, Fill = Tint.Brush(Tint.Yellow, 0.8), IsHitTestVisible = false };
            Canvas.SetLeft(r, Timeline.X(d.Start, hello.Duration, w) - 0.75);
            _canvas.Children.Add(r);
        }
        foreach (var (moment, x) in Timeline.Moments(hello, w))
        {
            var color = MomentColor(moment.Kind);
            var opacity = _momentsEnabled == false ? 0.3 : 1.0;
            var line = new Rectangle { Width = 2, Height = h - bar, Fill = Tint.Brush(color, opacity * 0.7), IsHitTestVisible = false };
            Canvas.SetLeft(line, Math.Clamp(x - 1, 0, Math.Max(0, w - 2)));
            _canvas.Children.Add(line);
            var marker = new Polygon
            {
                Points = new PointCollection { new(4, 0), new(8, 4), new(4, 8), new(0, 4) },
                Fill = Tint.Brush(color, opacity), IsHitTestVisible = false,
            };
            Canvas.SetLeft(marker, Math.Clamp(x - 4, 0, Math.Max(0, w - 8)));
            _canvas.Children.Add(marker);
        }
        _canvas.Children.Add(_playhead);
    }
}
