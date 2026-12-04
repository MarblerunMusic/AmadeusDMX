#!/usr/bin/env python3
"""Forward OS2L between one sender and multiple receivers."""

import argparse
import asyncio
import ipaddress
import json
import re
import socket
import sys
from collections.abc import AsyncGenerator, Callable
from contextlib import AsyncExitStack, asynccontextmanager
from dataclasses import dataclass

MAX_MESSAGE = 65536
QUEUE_SIZE = 256
RETRY_SECONDS = 2
IO_TIMEOUT = 5
SERVICE_TYPE = "_os2l._tcp.local."


def log(message: str) -> None:
    print(message, flush=True)


@dataclass(frozen=True)
class Endpoint:
    host: str
    port: int

    def __str__(self) -> str:
        host = f"[{self.host}]" if ":" in self.host else self.host
        return f"{host}:{self.port}"


def endpoint(value: str) -> Endpoint:
    if value.startswith("["):
        host, separator, rest = value[1:].partition("]")
        if not separator or not rest.startswith(":"):
            raise argparse.ArgumentTypeError("Use [IPv6]:port.")
        port = rest[1:]
    else:
        host, separator, port = value.rpartition(":")
        if not separator or ":" in host:
            raise argparse.ArgumentTypeError("Use host:port or [IPv6]:port.")
    if not host or not port.isascii() or not port.isdecimal() or not 1 <= int(port) <= 65535:
        raise argparse.ArgumentTypeError("Enter a host and a port from 1 to 65535.")
    return Endpoint(host, int(port))


def is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def local_ipv4_addresses() -> set[str]:
    import ifaddr

    addresses = set()
    for adapter in ifaddr.get_adapters():
        for item in adapter.ips:
            if not isinstance(item.ip, str):
                continue
            try:
                address = ipaddress.IPv4Address(item.ip)
            except ipaddress.AddressValueError:
                continue
            if not (address.is_loopback or address.is_unspecified or address.is_multicast):
                addresses.add(str(address))
    return addresses


@asynccontextmanager
async def advertise(listen: Endpoint, emit: Callable[[str], None] = log) -> AsyncGenerator[None, None]:
    try:
        from zeroconf import Error as ZeroconfError
        from zeroconf import IPVersion, ServiceInfo
        from zeroconf.asyncio import AsyncZeroconf

        addresses = local_ipv4_addresses()
    except ModuleNotFoundError as exc:
        if exc.name not in ("ifaddr", "zeroconf"):
            raise
        raise RuntimeError(
            "Automatic discovery needs zeroconf. Install it with: python -m pip install zeroconf "
            "(or use --no-discovery for direct IP)."
        ) from exc

    if listen.host != "0.0.0.0":
        if listen.host not in addresses:
            raise RuntimeError(
                "Automatic discovery requires 0.0.0.0 or a local non-loopback IPv4 listening address. "
                "For a loopback-only listener use --no-discovery."
            )
        addresses = {listen.host}
    if not addresses:
        raise RuntimeError("No local IPv4 network address is available for OS2L discovery; use --no-discovery.")

    interfaces = sorted(addresses)
    hostname = re.sub(r"[^a-zA-Z0-9-]", "-", socket.gethostname()).strip("-")[:30] or "computer"
    info = ServiceInfo(
        SERVICE_TYPE, f"Amadeus OS2L Splitter on {hostname}.{SERVICE_TYPE}",
        addresses=[socket.inet_aton(address) for address in interfaces],
        port=listen.port, server=f"{hostname}-os2l.local.",
    )
    zc = AsyncZeroconf(interfaces=interfaces, ip_version=IPVersion.V4Only)
    registered = False
    try:
        try:
            announcement = await zc.async_register_service(info, allow_name_change=True)
            registered = True
            await announcement
        except ZeroconfError as exc:
            raise RuntimeError(f"OS2L discovery registration failed: {exc}") from exc
        emit(f"Advertising {info.name} on {', '.join(interfaces)}:{listen.port}; waiting for VirtualDJ.")
        try:
            yield
        finally:
            if registered:
                goodbye = await zc.async_unregister_service(info)
                await goodbye
    finally:
        await zc.async_close()


class Frames:
    """Split concatenated JSON objects without losing bytes inside strings."""

    def __init__(self) -> None:
        self.buffer = bytearray()
        self.depth = 0
        self.quoted = False
        self.escaped = False

    def feed(self, data: bytes) -> list[bytes]:
        messages = []
        for byte in data:
            if self.depth == 0:
                if byte in b" \t\r\n":
                    continue
                if byte != ord("{"):
                    raise ValueError("Expected an OS2L JSON object.")
            self.buffer.append(byte)
            if len(self.buffer) > MAX_MESSAGE:
                raise ValueError("OS2L message exceeds 65536 bytes.")
            if self.quoted:
                if self.escaped:
                    self.escaped = False
                elif byte == ord("\\"):
                    self.escaped = True
                elif byte == ord('"'):
                    self.quoted = False
            elif byte == ord('"'):
                self.quoted = True
            elif byte == ord("{"):
                self.depth += 1
            elif byte == ord("}"):
                self.depth -= 1
            if self.depth == 0:
                message = bytes(self.buffer)
                try:
                    value = json.loads(message)
                except (json.JSONDecodeError, UnicodeDecodeError) as exc:
                    raise ValueError("Invalid OS2L JSON.") from exc
                if not isinstance(value, dict):
                    raise ValueError("Expected an OS2L JSON object.")
                messages.append(message)
                self.buffer.clear()
        return messages

    def finish(self) -> None:
        if self.buffer:
            raise ValueError("Connection ended during an OS2L message.")


class Splitter:
    def __init__(self, targets: list[Endpoint], emit: Callable[[str], None] = log) -> None:
        self.sender: asyncio.StreamWriter | None = None
        self.sender_task: asyncio.Task[None] | None = None
        self.feedback_lock = asyncio.Lock()
        self.emit = emit
        self.targets = [Target(address, self) for address in targets]

    async def accept(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        if self.sender is not None:
            self.emit("Rejected an additional sender; only one sender is supported.")
            writer.close()
            await writer.wait_closed()
            return
        self.sender = writer
        self.sender_task = asyncio.current_task()
        self.emit(f"Sender connected: {writer.get_extra_info('peername')}")
        frames = Frames()
        try:
            while data := await reader.read(4096):
                for message in frames.feed(data):
                    for target in self.targets:
                        target.enqueue(message)
            frames.finish()
        except (OSError, ValueError) as exc:
            self.emit(f"Sender connection error: {exc}")
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError as exc:
                self.emit(f"Sender close error: {exc}")
            self.emit("Sender disconnected.")
            self.sender = None
            self.sender_task = None

    async def feedback(self, message: bytes) -> None:
        async with self.feedback_lock:
            writer = self.sender
            if writer is None:
                return
            try:
                writer.write(message)
                await asyncio.wait_for(writer.drain(), IO_TIMEOUT)
            except (OSError, TimeoutError) as exc:
                self.emit(f"Sender feedback error: {exc}")
                writer.close()


class Target:
    def __init__(self, address: Endpoint, splitter: Splitter) -> None:
        self.address = address
        self.splitter = splitter
        self.queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=QUEUE_SIZE)
        self.writer: asyncio.StreamWriter | None = None
        self.missed = 0

    def enqueue(self, message: bytes) -> None:
        if self.writer is None:
            self.missed += 1
            if self.missed == 1:
                self.splitter.emit(f"Target {self.address} is disconnected; messages will be missed.")
            return
        try:
            self.queue.put_nowait(message)
        except asyncio.QueueFull:
            self.splitter.emit(f"Target {self.address} is too slow; disconnecting and dropping queued messages.")
            self.writer.close()
            self.writer = None
            self.missed += 1

    async def send(self, writer: asyncio.StreamWriter) -> None:
        while True:
            writer.write(await self.queue.get())
            await asyncio.wait_for(writer.drain(), IO_TIMEOUT)

    async def receive(self, reader: asyncio.StreamReader) -> None:
        frames = Frames()
        while data := await reader.read(4096):
            for message in frames.feed(data):
                await self.splitter.feedback(message)
        frames.finish()
        raise ConnectionError("Target closed the connection.")

    async def run(self) -> None:
        while True:
            writer = None
            tasks: list[asyncio.Task[None]] = []
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.address.host, self.address.port), IO_TIMEOUT
                )
                self.writer = writer
                self.splitter.emit(
                    f"Target connected: {self.address}" + (f" ({self.missed} messages missed)" if self.missed else "")
                )
                self.missed = 0
                tasks = [asyncio.create_task(self.send(writer)), asyncio.create_task(self.receive(reader))]
                done, _ = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
                for task in done:
                    task.result()
            except (OSError, ValueError, TimeoutError) as exc:
                self.splitter.emit(f"Target {self.address}: {exc}; retrying in {RETRY_SECONDS}s.")
            finally:
                self.writer = None
                for task in tasks:
                    task.cancel()
                if tasks:
                    await asyncio.gather(*tasks, return_exceptions=True)
                while not self.queue.empty():
                    self.queue.get_nowait()
                    self.missed += 1
                if writer is not None:
                    writer.close()
                    try:
                        await writer.wait_closed()
                    except OSError as exc:
                        self.splitter.emit(f"Target {self.address} close error: {exc}")
            await asyncio.sleep(RETRY_SECONDS)


async def run(listen: Endpoint, addresses: list[Endpoint], *, discovery: bool = True,
              emit: Callable[[str], None] = log) -> None:
    splitter = Splitter(addresses, emit)
    server = await asyncio.start_server(splitter.accept, listen.host, listen.port)
    async with AsyncExitStack() as stack:
        await stack.enter_async_context(server)
        tasks = [asyncio.create_task(target.run()) for target in splitter.targets]
        try:
            if discovery:
                emit("Starting OS2L automatic discovery on the local network.")
                await stack.enter_async_context(advertise(listen, emit))
            emit(f"Listening for VirtualDJ on {listen}")
            await asyncio.Event().wait()
        finally:
            if splitter.sender is not None:
                splitter.sender.close()
                if splitter.sender_task is not None:
                    await splitter.sender_task
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)


def validate_targets(listen: Endpoint, targets: list[Endpoint]) -> None:
    for target in targets:
        if target.port == listen.port and (
            target.host.lower() == listen.host.lower()
            or (is_loopback(target.host) and (is_loopback(listen.host) or listen.host in ("0.0.0.0", "::")))
        ):
            raise ValueError("A target cannot point back to the splitter's listening address.")
    if len(set(targets)) != len(targets):
        raise ValueError("Each target must be different.")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--listen", type=endpoint, metavar="HOST:PORT",
                        help="listening address (default: 0.0.0.0:50555, or 127.0.0.1:50555 without discovery)")
    parser.add_argument("--no-discovery", action="store_true",
                        help="disable OS2L advertising; configure VirtualDJ's os2lDirectIp instead")
    parser.add_argument("--target", type=endpoint, action="append", required=True, metavar="HOST:PORT",
                        help="receiver address; repeat for each program")
    args = parser.parse_args()
    listen = args.listen or Endpoint("127.0.0.1" if args.no_discovery else "0.0.0.0", 50555)
    try:
        validate_targets(listen, args.target)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        asyncio.run(run(listen, args.target, discovery=not args.no_discovery))
    except KeyboardInterrupt:
        log("Splitter stopped.")
    except (OSError, RuntimeError) as exc:
        print(f"Splitter startup or discovery error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
