import argparse
import asyncio
import sys
import uuid
from pathlib import Path

import pytest

from tools.os2l_splitter import MAX_MESSAGE, Endpoint, Frames, Splitter, endpoint


def test_frames_handle_fragmentation_concatenation_and_escaped_braces():
    frames = Frames()
    assert frames.feed(b'{"evt":"btn","name":"a ') == []
    assert frames.feed(b'} \\"b\\"","state":"on"}{"evt":"beat","pos":1}') == [
        b'{"evt":"btn","name":"a } \\"b\\"","state":"on"}',
        b'{"evt":"beat","pos":1}',
    ]
    frames.finish()


def test_frames_reject_invalid_oversized_and_incomplete_messages():
    with pytest.raises(ValueError, match="Invalid"):
        Frames().feed(b"{bad}")
    with pytest.raises(ValueError, match="exceeds"):
        Frames().feed(b'{"x":"' + b"a" * MAX_MESSAGE)
    frames = Frames()
    frames.feed(b'{"evt"')
    with pytest.raises(ValueError, match="during"):
        frames.finish()


@pytest.mark.parametrize("value", ["", "127.0.0.1:0", "127.0.0.1:65536", "::1:10001"])
def test_invalid_endpoints_are_rejected(value):
    with pytest.raises(argparse.ArgumentTypeError):
        endpoint(value)


def test_ipv6_endpoint():
    assert endpoint("[::1]:10001") == Endpoint("::1", 10001)


def test_discovery_finds_and_connects_splitter_on_loopback(monkeypatch):
    pytest.importorskip("zeroconf")
    from zeroconf import IPVersion, ServiceStateChange
    from zeroconf.asyncio import AsyncServiceBrowser, AsyncZeroconf

    import tools.os2l_splitter as splitter

    service_type = f"_os2ltest{uuid.uuid4().hex[:7]}._tcp.local."
    monkeypatch.setattr(splitter, "SERVICE_TYPE", service_type)
    monkeypatch.setattr(splitter, "local_ipv4_addresses", lambda: {"127.0.0.1"})

    async def scenario():
        found = asyncio.Future()
        removed = asyncio.Event()
        target_connection = asyncio.Future()
        shutdown = asyncio.Event()
        browser_zc = AsyncZeroconf(interfaces=["127.0.0.1"], ip_version=IPVersion.V4Only)

        async def accept_target(reader, writer):
            target_connection.set_result((reader, writer))
            await shutdown.wait()

        def changed(zeroconf, service_type, name, state_change):
            if state_change == ServiceStateChange.Added and not found.done():
                found.set_result(name)
            if state_change == ServiceStateChange.Removed:
                removed.set()

        browser = AsyncServiceBrowser(browser_zc.zeroconf, service_type, handlers=[changed])
        target_server = await asyncio.start_server(accept_target, "127.0.0.1", 0)
        reservation = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
        listen_port = reservation.sockets[0].getsockname()[1]
        reservation.close()
        await reservation.wait_closed()
        target_port = target_server.sockets[0].getsockname()[1]
        runner = asyncio.create_task(
            splitter.run(Endpoint("127.0.0.1", listen_port), [Endpoint("127.0.0.1", target_port)])
        )
        source_writer = target_writer = None
        try:
            name = await asyncio.wait_for(found, 10)
            info = await browser_zc.async_get_service_info(service_type, name, timeout=5000)
            assert info is not None
            assert info.port == listen_port
            assert info.parsed_addresses() == ["127.0.0.1"]
            target_reader, target_writer = await asyncio.wait_for(target_connection, 5)
            _, source_writer = await asyncio.open_connection(info.parsed_addresses()[0], info.port)
            message = b'{"evt":"btn","name":"Amadeus Spiral","state":"on"}'
            source_writer.write(message)
            await source_writer.drain()
            assert await asyncio.wait_for(target_reader.readexactly(len(message)), 5) == message
            source_writer.close()
            await source_writer.wait_closed()
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
            await asyncio.wait_for(removed.wait(), 10)
        finally:
            shutdown.set()
            if source_writer:
                source_writer.close()
            if target_writer:
                target_writer.close()
            runner.cancel()
            await asyncio.gather(runner, return_exceptions=True)
            target_server.close()
            await target_server.wait_closed()
            await browser.async_cancel()
            await browser_zc.async_close()

    asyncio.run(scenario())


def test_discovery_rejects_loopback_only_and_missing_network(monkeypatch):
    pytest.importorskip("zeroconf")
    import tools.os2l_splitter as splitter

    async def scenario():
        monkeypatch.setattr(splitter, "local_ipv4_addresses", lambda: {"192.0.2.10"})
        with pytest.raises(RuntimeError, match="loopback-only"):
            async with splitter.advertise(Endpoint("127.0.0.1", 50555)):
                pytest.fail("Loopback must not be advertised to the network")
        monkeypatch.setattr(splitter, "local_ipv4_addresses", set)
        with pytest.raises(RuntimeError, match="No local IPv4"):
            async with splitter.advertise(Endpoint("0.0.0.0", 50555)):
                pytest.fail("Discovery needs a usable network address")

    asyncio.run(scenario())


def test_os2l_service_registration_and_cleanup(monkeypatch):
    zeroconf = pytest.importorskip("zeroconf")
    zeroconf_asyncio = pytest.importorskip("zeroconf.asyncio")

    import tools.os2l_splitter as splitter

    calls = []

    class FakeZeroconf:
        def __init__(self, *, interfaces, ip_version):
            calls.append(("open", interfaces))

        async def async_register_service(self, info, *, allow_name_change):
            calls.append(("register", info.type, info.port, info.parsed_addresses(), allow_name_change))

            async def announced():
                calls.append(("announced",))

            return announced()

        async def async_unregister_service(self, info):
            calls.append(("unregister", info.type))

            async def goodbye():
                calls.append(("goodbye",))

            return goodbye()

        async def async_close(self):
            calls.append(("close",))

    monkeypatch.setattr(splitter, "local_ipv4_addresses", lambda: {"192.0.2.10"})
    monkeypatch.setattr(zeroconf_asyncio, "AsyncZeroconf", FakeZeroconf)

    async def scenario():
        async with splitter.advertise(Endpoint("0.0.0.0", 50555)):
            assert calls == [
                ("open", ["192.0.2.10"]),
                ("register", "_os2l._tcp.local.", 50555, ["192.0.2.10"], True),
                ("announced",),
            ]
        assert calls[-3:] == [("unregister", "_os2l._tcp.local."), ("goodbye",), ("close",)]

        class FailingZeroconf(FakeZeroconf):
            async def async_register_service(self, info, *, allow_name_change):
                raise zeroconf.Error("discovery unavailable")

        monkeypatch.setattr(zeroconf_asyncio, "AsyncZeroconf", FailingZeroconf)
        with pytest.raises(RuntimeError, match="discovery unavailable"):
            async with splitter.advertise(Endpoint("0.0.0.0", 50555)):
                pytest.fail("A failed registration must not be reported as ready")
        assert calls[-1] == ("close",)

    asyncio.run(scenario())


def test_missing_discovery_dependency_reports_installation(monkeypatch):
    import tools.os2l_splitter as splitter

    monkeypatch.setitem(sys.modules, "zeroconf", None)

    async def scenario():
        with pytest.raises(RuntimeError, match="pip install zeroconf"):
            async with splitter.advertise(Endpoint("0.0.0.0", 50555)):
                pytest.fail("Discovery needs zeroconf")

    asyncio.run(scenario())


def test_forwards_to_two_targets_and_merges_feedback():
    async def scenario():
        peers = [asyncio.Future(), asyncio.Future()]
        shutdown = asyncio.Event()
        servers = []
        tasks = []
        writers = []

        def handler(index):
            async def accept(reader, writer):
                peers[index].set_result((reader, writer))
                await shutdown.wait()
            return accept

        try:
            for index in range(2):
                servers.append(await asyncio.start_server(handler(index), "127.0.0.1", 0))
            targets = [Endpoint("127.0.0.1", server.sockets[0].getsockname()[1]) for server in servers]
            splitter = Splitter(targets)
            tasks = [asyncio.create_task(target.run()) for target in splitter.targets]
            connections = await asyncio.wait_for(asyncio.gather(*peers), 5)
            writers.extend(writer for _, writer in connections)
            upstream_server = await asyncio.start_server(splitter.accept, "127.0.0.1", 0)
            servers.append(upstream_server)
            source_reader, source_writer = await asyncio.open_connection(
                "127.0.0.1", upstream_server.sockets[0].getsockname()[1]
            )
            writers.append(source_writer)

            first = b'{"evt":"btn","name":"Amadeus Spiral","state":"on"}'
            second = b'{"evt":"beat","pos":12}'
            source_writer.write(first[:12])
            await source_writer.drain()
            source_writer.write(first[12:] + second)
            await source_writer.drain()
            for reader, _ in connections:
                assert await asyncio.wait_for(reader.readexactly(len(first + second)), 5) == first + second

            feedback = [b'{"evt":"feedback","name":"one","state":"on"}',
                        b'{"evt":"feedback","name":"two","state":"off"}']
            for (_, writer), message in zip(connections, feedback):
                writer.write(message)
                await writer.drain()
            frames = Frames()
            received = []
            while len(received) < 2:
                received.extend(frames.feed(await asyncio.wait_for(source_reader.read(4096), 5)))
            assert set(received) == set(feedback)
        finally:
            shutdown.set()
            for writer in writers:
                writer.close()
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for server in servers:
                server.close()
                await server.wait_closed()

    asyncio.run(scenario())


def test_standalone_command_forwards_messages():
    async def scenario():
        peer = asyncio.Future()
        shutdown = asyncio.Event()

        async def accept(reader, writer):
            peer.set_result((reader, writer))
            await shutdown.wait()

        receiver = await asyncio.start_server(accept, "127.0.0.1", 0)
        reservation = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
        listen_port = reservation.sockets[0].getsockname()[1]
        reservation.close()
        await reservation.wait_closed()
        target_port = receiver.sockets[0].getsockname()[1]
        script = Path(__file__).resolve().parents[1] / "tools" / "os2l_splitter.py"
        process = await asyncio.create_subprocess_exec(
            sys.executable, "-S", str(script), "--no-discovery", "--listen", f"127.0.0.1:{listen_port}",
            "--target", f"127.0.0.1:{target_port}", stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT,
        )
        source_writer = target_writer = None
        try:
            assert process.stdout is not None
            assert b"Listening for VirtualDJ" in await asyncio.wait_for(process.stdout.readline(), 5)
            target_reader, target_writer = await asyncio.wait_for(peer, 5)
            assert b"Target connected" in await asyncio.wait_for(process.stdout.readline(), 5)
            _, source_writer = await asyncio.open_connection("127.0.0.1", listen_port)
            message = b'{"evt":"btn","name":"Amadeus Spiral","state":"on"}'
            source_writer.write(message)
            await source_writer.drain()
            assert await asyncio.wait_for(target_reader.readexactly(len(message)), 5) == message
        finally:
            shutdown.set()
            if source_writer:
                source_writer.close()
            if target_writer:
                target_writer.close()
            if process.returncode is None:
                process.terminate()
            await process.wait()
            receiver.close()
            await receiver.wait_closed()

    asyncio.run(scenario())


def test_missing_target_reconnects_without_replaying_missed_messages(monkeypatch):
    monkeypatch.setattr("tools.os2l_splitter.RETRY_SECONDS", 0.1)

    async def scenario():
        reservation = await asyncio.start_server(lambda _r, w: w.close(), "127.0.0.1", 0)
        port = reservation.sockets[0].getsockname()[1]
        reservation.close()
        await reservation.wait_closed()
        splitter = Splitter([Endpoint("127.0.0.1", port)])
        target = splitter.targets[0]
        task = asyncio.create_task(target.run())
        peers = asyncio.Queue()
        shutdown = asyncio.Event()
        server = None
        writer = None

        async def accept(reader, accepted):
            peers.put_nowait((reader, accepted))
            await shutdown.wait()

        try:
            target.enqueue(b'{"evt":"beat","pos":1}')
            assert target.missed == 1
            server = await asyncio.start_server(accept, "127.0.0.1", port)
            reader, writer = await asyncio.wait_for(peers.get(), 5)
            async with asyncio.timeout(5):
                while target.writer is None:
                    await asyncio.sleep(0.01)
            message = b'{"evt":"btn","name":"Amadeus Auto","state":"on"}'
            target.enqueue(message)
            assert await asyncio.wait_for(reader.readexactly(len(message)), 5) == message
            assert target.missed == 0
            writer.close()
            await writer.wait_closed()
            async with asyncio.timeout(5):
                while target.writer is not None:
                    await asyncio.sleep(0.01)
            target.enqueue(b'{"evt":"beat","pos":2}')
            assert target.missed == 1
            reader, writer = await asyncio.wait_for(peers.get(), 5)
            async with asyncio.timeout(5):
                while target.writer is None:
                    await asyncio.sleep(0.01)
            target.enqueue(message)
            assert await asyncio.wait_for(reader.readexactly(len(message)), 5) == message
        finally:
            shutdown.set()
            if writer:
                writer.close()
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            if server:
                server.close()
                await server.wait_closed()

    asyncio.run(scenario())
