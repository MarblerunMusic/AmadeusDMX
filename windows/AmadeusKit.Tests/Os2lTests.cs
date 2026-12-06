using System.Net;
using System.Net.Sockets;
using System.Text;
using System.Threading.Channels;
using AmadeusDMX;

namespace AmadeusKit.Tests;

public class Os2lTests
{
    sealed class Advert : IDisposable
    {
        public bool Disposed { get; private set; }
        public void Dispose() => Disposed = true;
    }

    static readonly TimeSpan Timeout = TimeSpan.FromSeconds(5);

    [Fact]
    public async Task StreamAcceptsFragmentedAndConcatenatedMessages()
    {
        var buttons = Channel.CreateUnbounded<string>();
        var advert = new Advert();
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, callback) => { callback(0); return advert; });
        receiver.OnButton = name => buttons.Writer.TryWrite(name);
        receiver.Start();
        using var client = new TcpClient();
        await client.ConnectAsync(IPAddress.Loopback, receiver.Port);
        var stream = client.GetStream();
        await stream.WriteAsync(Encoding.UTF8.GetBytes("""{"evt":"btn","name":"Amadeus Sp"""));
        await stream.WriteAsync(Encoding.UTF8.GetBytes("""
            iral","state":"on"}{"evt":"btn","name":"released","state":"off"}{"evt":"beat","pos":1}{"evt":"btn","name":"brace } and \"quote\"","state":"on"}{"evt":"btn","name":"Amadeus Auto","state":"on"}
            """));
        Assert.Equal("Amadeus Spiral", await buttons.Reader.ReadAsync().AsTask().WaitAsync(Timeout));
        Assert.Equal("brace } and \"quote\"", await buttons.Reader.ReadAsync().AsTask().WaitAsync(Timeout));
        Assert.Equal("Amadeus Auto", await buttons.Reader.ReadAsync().AsTask().WaitAsync(Timeout));
        Assert.False(buttons.Reader.TryRead(out _));

        receiver.Dispose();
        Assert.True(advert.Disposed);
        using var afterStop = new TcpClient();
        await Assert.ThrowsAsync<SocketException>(async () => await afterStop.ConnectAsync(IPAddress.Loopback, receiver.Port));
    }

    [Theory]
    [InlineData("{bad}", "Invalid OS2L JSON")]
    [InlineData("not json", "Expected an OS2L JSON object")]
    [InlineData("{\"evt\":\"btn\",\"name\":\"x\",\"state\":\"unknown\"}", "Invalid OS2L button event")]
    public async Task InvalidMessagesReportErrors(string input, string expected)
    {
        var error = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        var button = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, _) => new Advert());
        receiver.OnStatus = status => { if (status.StartsWith("OS2L connection:")) error.TrySetResult(status); };
        receiver.OnButton = name => button.TrySetResult(name);
        receiver.Start();
        using var client = new TcpClient();
        await client.ConnectAsync(IPAddress.Loopback, receiver.Port);
        await client.GetStream().WriteAsync(Encoding.UTF8.GetBytes(input));
        Assert.Contains(expected, await error.Task.WaitAsync(Timeout));
        using var reconnect = new TcpClient();
        await reconnect.ConnectAsync(IPAddress.Loopback, receiver.Port);
        await reconnect.GetStream().WriteAsync("""{"evt":"btn","name":"Amadeus Auto","state":"on"}"""u8.ToArray());
        Assert.Equal("Amadeus Auto", await button.Task.WaitAsync(Timeout));
    }

    [Fact]
    public async Task IncompleteMessageReportsError()
    {
        var error = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, _) => new Advert());
        receiver.OnStatus = status => { if (status.StartsWith("OS2L connection:")) error.TrySetResult(status); };
        receiver.Start();
        using var client = new TcpClient();
        await client.ConnectAsync(IPAddress.Loopback, receiver.Port);
        await client.GetStream().WriteAsync("{\"evt\":\"btn\""u8.ToArray());
        client.Client.Shutdown(SocketShutdown.Send);
        Assert.Contains("Incomplete", await error.Task.WaitAsync(Timeout));
    }

    [Fact]
    public async Task OversizedMessageReportsError()
    {
        var error = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, _) => new Advert());
        receiver.OnStatus = status => { if (status.StartsWith("OS2L connection:")) error.TrySetResult(status); };
        receiver.Start();
        using var client = new TcpClient();
        await client.ConnectAsync(IPAddress.Loopback, receiver.Port);
        await client.GetStream().WriteAsync(Encoding.UTF8.GetBytes("{\"" + new string('x', 16384)));
        Assert.Contains("too large", await error.Task.WaitAsync(Timeout));
    }

    [Fact]
    public void DiscoveryFailureIsReported()
    {
        string? status = null;
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, callback) => { callback(123); return new Advert(); });
        receiver.OnStatus = text => status = text;
        receiver.Start();
        Assert.Contains("123", status);
    }

    [Fact]
    public void DiscoveryStartupFailureIsReported()
    {
        string? status = null;
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, _) => null);
        receiver.OnStatus = text => status = text;
        receiver.Start();
        Assert.Equal("OS2L discovery could not start.", status);
    }

    [Fact]
    public async Task DirectListenerUsesFixedPortWithoutAdvertising()
    {
        var reservation = new TcpListener(IPAddress.Loopback, 0);
        reservation.Start();
        var port = ((IPEndPoint)reservation.LocalEndpoint).Port;
        reservation.Stop();
        var button = new TaskCompletionSource<string>(TaskCreationOptions.RunContinuationsAsynchronously);
        var advertised = false;
        using var receiver = new Os2lReceiver(IPAddress.Loopback, (_, _) => { advertised = true; return new Advert(); },
            port: port, discovery: false);
        receiver.OnButton = name => button.TrySetResult(name);
        receiver.Start();
        Assert.False(advertised);
        Assert.Equal(port, receiver.Port);
        using var client = new TcpClient();
        await client.ConnectAsync(IPAddress.Loopback, port);
        await client.GetStream().WriteAsync("""{"evt":"btn","name":"Amadeus Spiral","state":"on"}"""u8.ToArray());
        Assert.Equal("Amadeus Spiral", await button.Task.WaitAsync(Timeout));
    }

    [Fact]
    public void DirectListenerReportsOccupiedPort()
    {
        var reservation = new TcpListener(IPAddress.Loopback, 0);
        reservation.Start();
        try
        {
            var port = ((IPEndPoint)reservation.LocalEndpoint).Port;
            string? status = null;
            using var receiver = new Os2lReceiver(IPAddress.Loopback, port: port, discovery: false);
            receiver.OnStatus = text => status = text;
            receiver.Start();
            Assert.StartsWith("OS2L could not start:", status);
        }
        finally { reservation.Stop(); }
    }

    [Fact]
    public void WallButtonNamesMapOnlyKnownScenes()
    {
        Assert.Equal(WallScene.Spiral, WallScenes.FromOs2lButton("AMadeus spiral"));
        Assert.Equal(WallScene.Auto, WallScenes.FromOs2lButton("Amadeus Auto"));
        Assert.Equal(WallScene.Off, WallScenes.FromOs2lButton("Amadeus Off"));
        Assert.Null(WallScenes.FromOs2lButton("Spiral"));
        Assert.Null(WallScenes.FromOs2lButton("Amadeus Unknown"));
    }
}
