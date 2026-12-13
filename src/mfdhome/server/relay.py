"""``mfdhome relay``: forward a port to another server (the house's add-on over a VPN),
so a panel on another network can reach it through this machine."""

from __future__ import annotations

import asyncio
import contextlib
import logging

logger = logging.getLogger(__name__)


async def _pipe(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while data := await reader.read(65536):
            writer.write(data)
            await writer.drain()
    except ConnectionError:
        pass
    finally:
        writer.close()
        with contextlib.suppress(ConnectionError):
            await writer.wait_closed()


async def relay(target_host: str, target_port: int, host: str, port: int) -> asyncio.Server:
    """Start forwarding connections on ``host:port`` to ``target_host:target_port``
    (bytes both ways, as they come). Returns the listening server."""

    async def connection(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            up_reader, up_writer = await asyncio.open_connection(target_host, target_port)
        except OSError as exc:
            logger.warning("cannot reach %s:%d: %s", target_host, target_port, exc)
            writer.close()
            return
        await asyncio.gather(_pipe(reader, up_writer), _pipe(up_reader, writer))

    server = await asyncio.start_server(connection, host, port)
    logger.info("relaying %s:%d to %s:%d", host, port, target_host, target_port)
    return server


async def run_relay(target_host: str, target_port: int, host: str, port: int) -> None:
    """Relay until cancelled."""
    server = await relay(target_host, target_port, host, port)
    async with server:
        await server.serve_forever()
