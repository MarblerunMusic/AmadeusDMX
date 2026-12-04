using System.Net;
using System.Net.Sockets;
using System.Text.Json;

namespace AmadeusKit;

/// One OS2L sender over TCP. OS2L sends consecutive JSON objects, not necessarily separated by newlines.
public sealed class Os2lReceiver : IDisposable
{
    const int MaxMessage = 16384;
    readonly IPAddress _address;
    readonly int _port;
    readonly bool _discovery;
    readonly Func<int, Action<uint>, IDisposable?> _advertise;
    readonly CancellationTokenSource _stop = new();
    TcpListener? _listener;
    TcpClient? _client;
    IDisposable? _advert;

    public Action<string>? OnButton { get; set; }
    public Action<string>? OnStatus { get; set; }
    public int Port { get; private set; }

    public Os2lReceiver(IPAddress? address = null, Func<int, Action<uint>, IDisposable?>? advertise = null,
                        int port = 0, bool discovery = true)
    {
        _address = address ?? IPAddress.IPv6Any;
        _port = port;
        _discovery = discovery;
        _advertise = advertise ?? ((port, callback) => OperatingSystem.IsWindows()
            ? DnsSd.Register("Amadeus DMX", "_os2l._tcp", port, callback) : null);
    }

    public void Start()
    {
        try
        {
            _listener = new TcpListener(_address, _port);
            if (_address.Equals(IPAddress.IPv6Any)) _listener.Server.DualMode = true;
            _listener.Start();
            Port = ((IPEndPoint)_listener.LocalEndpoint).Port;
            if (!_discovery)
            {
                OnStatus?.Invoke($"OS2L: listening on {_address}:{Port}");
                _ = Accept(_stop.Token);
                return;
            }
            OnStatus?.Invoke("OS2L: starting discovery…");
            _advert = _advertise(Port, status =>
            {
                if (!_stop.IsCancellationRequested)
                    OnStatus?.Invoke(status == 0 ? $"OS2L: waiting for VirtualDJ (port {Port})"
                        : $"OS2L discovery failed (Windows error {status}).");
            });
            if (_advert is null)
            {
                OnStatus?.Invoke("OS2L discovery could not start.");
                _listener.Stop();
                return;
            }
            _ = Accept(_stop.Token);
        }
        catch (SocketException e)
        {
            OnStatus?.Invoke($"OS2L could not start: {e.Message}");
            _listener?.Stop();
        }
    }

    async Task Accept(CancellationToken ct)
    {
        try
        {
            while (!ct.IsCancellationRequested)
            {
                using var client = await _listener!.AcceptTcpClientAsync(ct);
                _client = client;
                OnStatus?.Invoke("OS2L: sender connected");
                var status = _discovery ? $"OS2L: waiting for VirtualDJ (port {Port})" : $"OS2L: listening on {_address}:{Port}";
                try { await Read(client.GetStream(), ct); }
                catch (Exception e) when (e is IOException or SocketException or InvalidDataException)
                {
                    status = $"OS2L connection: {e.Message}";
                }
                _client = null;
                if (!ct.IsCancellationRequested) OnStatus?.Invoke(status);
            }
        }
        catch (OperationCanceledException) when (ct.IsCancellationRequested) { }
        catch (ObjectDisposedException) when (ct.IsCancellationRequested) { }
        catch (SocketException e) { if (!ct.IsCancellationRequested) OnStatus?.Invoke($"OS2L listener: {e.Message}"); }
    }

    async Task Read(NetworkStream stream, CancellationToken ct)
    {
        var buffer = new byte[4096];
        using var message = new MemoryStream();
        var depth = 0;
        var quoted = false;
        var escaped = false;
        while (true)
        {
            var n = await stream.ReadAsync(buffer, ct);
            if (n == 0)
            {
                if (depth != 0) throw new InvalidDataException("Incomplete OS2L message.");
                return;
            }
            for (var i = 0; i < n; i++)
            {
                var b = buffer[i];
                if (depth == 0)
                {
                    if (b is 32 or 9 or 10 or 13) continue;
                    if (b != (byte)'{') throw new InvalidDataException("Expected an OS2L JSON object.");
                }
                message.WriteByte(b);
                if (message.Length > MaxMessage) throw new InvalidDataException("OS2L message is too large.");
                if (quoted)
                {
                    if (escaped) escaped = false;
                    else if (b == (byte)'\\') escaped = true;
                    else if (b == (byte)'"') quoted = false;
                }
                else if (b == (byte)'"') quoted = true;
                else if (b == (byte)'{') depth++;
                else if (b == (byte)'}') depth--;
                if (depth != 0) continue;
                Button(message.GetBuffer().AsMemory(0, (int)message.Length));
                message.SetLength(0);
            }
        }
    }

    void Button(ReadOnlyMemory<byte> json)
    {
        try
        {
            using var doc = JsonDocument.Parse(json);
            var root = doc.RootElement;
            if (!root.TryGetProperty("evt", out var evt) || evt.ValueKind != JsonValueKind.String)
                throw new InvalidDataException("OS2L event is missing its type.");
            if (evt.GetString() != "btn") return;
            if (!root.TryGetProperty("name", out var name) || name.ValueKind != JsonValueKind.String ||
                !root.TryGetProperty("state", out var state) || state.ValueKind != JsonValueKind.String ||
                state.GetString() is not ("on" or "off"))
                throw new InvalidDataException("Invalid OS2L button event.");
            if (state.GetString() == "on" && name.GetString() is { } text) OnButton?.Invoke(text);
        }
        catch (JsonException e) { throw new InvalidDataException("Invalid OS2L JSON.", e); }
    }

    public void Dispose()
    {
        _stop.Cancel();
        _client?.Dispose();
        _listener?.Stop();
        _advert?.Dispose();
    }
}
