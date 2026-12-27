// Where the Show page puts the 3D stage, and the stage's controls (the camera, flying, the LED wall scene, haze,
// exposure) that StageControls turns.
//
// The stage itself is Render/StageView with its StageController (the Direct3D port of mac/Sources/AmadeusDMX/Render).
// StageSettings holds what Swift's StageController publishes, under the same names; Create hands them on.
namespace AmadeusDMX;

/// What the Show page sets on the stage (Swift's StageController's @Published properties).
public sealed class StageSettings : Observable
{
    /// Swift's CameraPreset (Render/Camera.swift): its raw value (the title) and its symbol, in its order.
    public static readonly IReadOnlyList<(string RawValue, string Symbol)> Presets =
    [
        ("Front of House", "person.2"), ("In the Crowd", "person.3.sequence"), ("Drone", "airplane"),
        ("Side", "arrow.left.and.right"), ("DJ", "headphones"), ("Plan", "square.grid.3x3"),
    ];

    /// A preset's name for people (its raw value is the English one).
    public static string PresetTitle(string raw) => raw switch
    {
        "Front of House" => L("Front of House"), "In the Crowd" => L("In the Crowd"), "Drone" => L("Drone"),
        "Side" => L("Side"), "DJ" => L("DJ"), "Plan" => L("Plan"), _ => raw,
    };

    /// Swift's WallScene (Render/WallRenderer.swift): raw value, title, symbol.
    public static IReadOnlyList<(string RawValue, string Title, string Symbol)> WallScenes =>
    [
        ("auto", L("Director's Choice"), "wand.and.stars"), ("off", L("Off"), "rectangle.slash"), ("ambient", L("Ambient"), "cloud.fog"),
        ("starfield", L("Starfield"), "sparkles"),
        ("runner", L("Runner"), "figure.run"), ("dancer", L("Dancer"), "figure.dance"), ("crowd", L("Crowd"), "person.3"),
        ("pong", L("Pong"), "gamecontroller"), ("shapes", L("Shapes"), "triangle"), ("lines", L("Lines"), "barcode"),
        ("grid", L("Grid"), "mountain.2"), ("wolf", L("Wolf"), "pawprint"), ("claws", L("Claws"), "line.diagonal"),
        ("spikes", L("Spikes"), "bolt"), ("words", L("Words"), "textformat.size"),
        ("equalizer", L("Equalizer"), "chart.bar"), ("scope", L("Scope"), "waveform"), ("tunnel", L("Tunnel"), "circle.circle"),
        ("psychedelic", L("Psychedelic"), "circle.hexagongrid"),
        ("kaleidoscope", L("Kaleidoscope"), "hexagon"), ("particles", L("Particles"), "sparkles"),
        ("rain", L("Rain"), "cloud.rain"), ("rings", L("Rings"), "circle.circle"),
        ("waves", L("Waves"), "waveform.path"), ("orbits", L("Orbits"), "atom"),
        ("spiral", L("Spiral"), "circle.circle"), ("spokes", L("Spokes"), "sparkles"),
        ("diamonds", L("Diamonds"), "hexagon"), ("checker", L("Checker"), "square.grid.3x3"),
        ("bubbles", L("Bubbles"), "circle.circle"), ("lattice", L("Lattice"), "barcode"),
        ("lightning", L("Lightning"), "bolt"), ("prism", L("Prism"), "triangle"),
    ];

    // -camera Plan / Drone … (development), as on the Mac
    string _preset = Defaults.Standard.String("camera") is { } c && Presets.Any(p => p.RawValue == c) ? c : "Front of House";
    double _haze = 0.6, _exposure = 1.0;
    bool _autoOrbit, _fly, _showCam;
    string _wallScene = "auto";
    bool _wallAutoReturn = true;
    LiveFeed? _feed;
    readonly WallPhraseOverride _wallOverride = new();
    readonly UIThread _ui = UIThread.Current();
    Os2lReceiver? _os2l;
    bool _os2lEnabled = Defaults.Standard.Bool("os2lEnabled");
    bool _os2lDirect = Defaults.Standard.Bool("os2lDirect");
    string _os2lAddress = Defaults.Standard.String("os2lAddress") ?? "127.0.0.1";
    string _os2lPort = Defaults.Standard.String("os2lPort") ?? "10001";
    string _os2lStatus = "OS2L: off";

    public bool Os2lEnabled
    {
        get => _os2lEnabled;
        set
        {
            if (!Set(ref _os2lEnabled, value)) return;
            Defaults.Standard.Set("os2lEnabled", value);
            StartOs2l();
        }
    }

    public string Os2lStatus { get => _os2lStatus; private set => Set(ref _os2lStatus, value); }
    public bool Os2lDirect => _os2lDirect;
    public string Os2lAddress => _os2lAddress;
    public string Os2lPort => _os2lPort;

    public bool ConfigureOs2l(bool direct, string address, string port, out string error)
    {
        address = address.Trim();
        port = port.Trim();
        if (!System.Net.IPAddress.TryParse(address, out _) || !int.TryParse(port, out var number) || number is < 1 or > 65535)
        {
            error = L("Enter a valid local IP address and a port from 1 to 65535.");
            return false;
        }
        _os2lDirect = direct;
        _os2lAddress = address;
        _os2lPort = port;
        Defaults.Standard.Set("os2lDirect", direct);
        Defaults.Standard.Set("os2lAddress", address);
        Defaults.Standard.Set("os2lPort", port);
        error = "";
        StartOs2l();
        return true;
    }

    public void StartOs2l()
    {
        StopOs2l();
        if (!Os2lEnabled) return;
        System.Net.IPAddress? address = null;
        var port = 0;
        if (Os2lDirect && (!System.Net.IPAddress.TryParse(Os2lAddress, out address) ||
                           !int.TryParse(Os2lPort, out port) || port is < 1 or > 65535))
        {
            Os2lStatus = L("OS2L: invalid direct address or port; check OS2L settings.");
            return;
        }
        var receiver = new Os2lReceiver(address, port: port, discovery: !Os2lDirect);
        _os2l = receiver;
        receiver.OnStatus = status => _ui.Post(() => { if (_os2l == receiver) Os2lStatus = status; });
        receiver.OnButton = name => _ui.Post(() =>
        {
            if (_os2l == receiver && AmadeusDMX.WallScenes.FromOs2lButton(name) is { } scene)
                WallScene = scene.RawValue();
        });
        receiver.Start();
    }

    public void StopOs2l()
    {
        var receiver = _os2l;
        _os2l = null;
        receiver?.Dispose();
        Os2lStatus = "OS2L: off";
    }

    public void Follow(LiveFeed feed)
    {
        _feed = feed;
        feed.PropertyChanged += (_, e) =>
        {
            if (e.PropertyName is nameof(LiveFeed.Hello) or nameof(LiveFeed.Phrase)) FollowPhrase();
        };
    }

    (string Track, int Phrase)? CurrentPhrase() =>
        _feed?.Hello is { } h && _feed.Phrase >= 0 && _feed.Phrase < h.Plan.Count
            ? (h.Track, _feed.Phrase) : null;

    void FollowPhrase()
    {
        if (!WallAutoReturn || WallScene == "auto" || CurrentPhrase() is not { } current) return;
        if (_wallOverride.Changed(current)) WallScene = "auto";
    }

    public bool WallAutoReturn
    {
        get => _wallAutoReturn;
        set
        {
            if (Set(ref _wallAutoReturn, value)) _wallOverride.Select(value ? CurrentPhrase() : null);
        }
    }

    /// The camera preset (CameraPreset's raw value).
    public string Preset { get => _preset; set => Set(ref _preset, value); }
    public double Haze { get => _haze; set => Set(ref _haze, value); }
    public double Exposure { get => _exposure; set => Set(ref _exposure, value); }
    public bool AutoOrbit { get => _autoOrbit; set => Set(ref _autoOrbit, value); }
    /// Show Cam: the camera films the show by itself (moving the camera by hand ends it).
    public bool ShowCam { get => _showCam; set => Set(ref _showCam, value); }
    /// Fly through the room: you are the camera (the stage takes the keys).
    public bool Fly { get => _fly; set => Set(ref _fly, value); }
    /// The LED wall's scene (WallScene's raw value; "auto": the director's choice).
    public string WallScene
    {
        get => _wallScene;
        set
        {
            _wallOverride.Select(value != "auto" && WallAutoReturn ? CurrentPhrase() : null);
            if (Set(ref _wallScene, value) && AmadeusDMX.WallScenes.FromRawValue(value) is { } scene)
                WallSource.Shared.Force = scene;
        }
    }

    public string WallSymbol => WallScenes.FirstOrDefault(s => s.RawValue == WallScene).Symbol ?? "tv";
}

public static class StageHost
{
    /// The 3D stage for the Show page (Swift's `StageView(controller: stage)` in ShowView). Made again whenever
    /// the page switches back from Perform Only (no stage at all meanwhile: nothing drawn 60 times a second).
    public static FrameworkElement Create(AppModel model, StageSettings stage)
    {
        var controller = new StageController { FollowsRoom = true, Input = () => (model.StageInput(), model.Feed.LatestFullFrame) };
        bool applying = false;
        void Apply()   // StageControls' bindings
        {
            applying = true;
            if (CameraPresets.FromRawValue(stage.Preset) is { } p) controller.Preset = p;
            controller.Haze = stage.Haze;
            controller.Exposure = stage.Exposure;
            controller.AutoOrbit = stage.AutoOrbit;
            controller.ShowCam = stage.ShowCam;
            controller.Fly = stage.Fly;
            if (WallScenes.FromRawValue(stage.WallScene) is { } w) controller.WallScene = w;
            applying = false;
        }
        Apply();
        stage.PropertyChanged += (_, _) => Apply();
        // and back: the stage's own F / Esc fly and land; moving the camera by hand ends Show Cam
        controller.PropertyChanged += (_, e) =>
        {
            if (applying) return;
            if (e.PropertyName == nameof(StageController.Fly)) stage.Fly = controller.Fly;
            if (e.PropertyName == nameof(StageController.ShowCam)) stage.ShowCam = controller.ShowCam;
        };
        return new StageView(controller);
    }
}
