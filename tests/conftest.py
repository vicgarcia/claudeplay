import asyncio
import socket
import sys
from pathlib import Path

import pytest
from fastmcp import Client

from claudeplay import config, gateway, toolkit

HERE = Path(__file__).parent
FAKE_SERVER = str(HERE / 'fake_server.py')
FAKE_OBSIDIAN = str(HERE / 'fake_obsidian.py')
FAKE_SLOW = str(HERE / 'fake_slow.py')


@pytest.fixture(autouse=True)
def isolated_home(tmp_path, monkeypatch):
    ''' keep tests away from the real config and credentials '''
    monkeypatch.setenv('CLAUDEPLAY_HOME', str(tmp_path / 'home'))
    return tmp_path / 'home'


@pytest.fixture(autouse=True)
def isolated_logs(tmp_path, monkeypatch):
    ''' and away from the real logs '''
    monkeypatch.setenv('CLAUDEPLAY_LOGS', str(tmp_path / 'logs'))
    return tmp_path / 'logs'


def fake(name: str, **kwargs) -> config.ServerConfig:
    ''' a server config that launches the fake backend with the current interpreter '''
    return config.ServerConfig(name=name, command=sys.executable, args=(FAKE_SERVER,), **kwargs)


def slow(name: str = 'slow', **kwargs) -> config.ServerConfig:
    ''' the fake with a long call that reports its progress '''
    return config.ServerConfig(name=name, command=sys.executable, args=(FAKE_SLOW,), **kwargs)


def obsidian(enabled: bool = True) -> config.ServerConfig:
    ''' the fake obsidian, which has obsidian-mcp's tool names and arguments '''
    return config.ServerConfig(name='obsidian', command=sys.executable, args=(FAKE_OBSIDIAN,), enabled=enabled)


def free_port() -> int:
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


async def wait_for_probes(board: gateway.StatusBoard) -> None:
    for _ in range(300):
        if not any(s.state == gateway.STARTING for s in board.servers.values()):
            return
        await asyncio.sleep(0.05)


def session(cfg: config.GatewayConfig, steps, tk: toolkit.Toolkit | None = None, raw: bool = False, **build):
    ''' run steps(client, board) against a fresh gateway, then let the probes finish before closing it

    closing while a probe is still connecting leaves fastmcp's half-made session behind as a warning
    '''
    async def go():
        gw, board = gateway.build(cfg, tk, raw=raw, **build)
        async with Client(gw, mode='legacy') as client:
            result = await steps(client, board)
            await wait_for_probes(board)
        return result

    return asyncio.run(go())


async def names(client, board=None) -> list[str]:
    return [t.name for t in await client.list_tools()]


async def tools(client, board=None) -> dict:
    return {t.name: t for t in await client.list_tools()}
