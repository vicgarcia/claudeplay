'''background tasks: a task: true tool answers a task-capable client with a task, and runs in the gateway'''

import asyncio
import logging
import time
from datetime import timedelta

import pytest
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import AuthMiddleware
from fastmcp_tasks import call_tool_task

from claudeplay import auth, config, gateway, tasks, toolkit

from conftest import fake, free_port, slow, wait_for_probes
from test_auth import ME, StubGithub, serve_gateway

TASKED = '''
servers:
  slow:
    tools:
      - source: wait
        name: long_wait
        task: true
        description_append: runs in the background.
      - source: ping
'''


def cfg_of(*servers: config.ServerConfig) -> config.GatewayConfig:
    return config.GatewayConfig(servers=tuple(servers))


def run(steps, text: str = TASKED, servers=None, mode: str | None = None):
    ''' steps(client) against a gateway over the slow fake, once its probes finish; mode None is the modern protocol '''
    cfg = cfg_of(*(servers or (slow(),)))
    tk = toolkit.parse(text, cfg)

    async def go():
        gw, board = gateway.build(cfg, tk)
        async with Client(gw, **({'mode': mode} if mode else {})) as client:
            await wait_for_probes(board)
            return await steps(client)

    return asyncio.run(go())


def test_a_task_tool_answers_at_once_shows_progress_as_its_status_and_then_its_result():
    async def steps(client):
        tool = {t.name: t for t in await client.list_tools()}['long_wait']
        started = time.monotonic()
        task = await call_tool_task(client, 'long_wait', {'steps': 6})
        answered = time.monotonic() - started
        messages = set()
        for _ in range(20):
            status = await task.status()
            if status.status != 'working':
                break
            messages.add(status.status_message)
            await asyncio.sleep(0.2)
        result = await task.result()
        return tool, answered, messages, result.content[0].text

    tool, answered, messages, text = run(steps)
    # the toolkit's changes reach the background tool, which has the backend's schema
    assert tool.description.endswith('runs in the background.')
    assert set(tool.input_schema['properties']) == {'steps'}
    # 6 steps take over 2 seconds; the task comes back long before
    assert answered < 1.0
    assert any(m and m.startswith('step ') for m in messages)
    assert text == 'waited 6 steps'


def test_a_client_without_tasks_gets_an_ordinary_call():
    async def steps(client):
        return (await client.call_tool('long_wait', {'steps': 1})).content[0].text

    assert run(steps, mode='legacy') == 'waited 1 steps'


def test_a_modern_client_can_still_call_a_task_tool_and_wait_for_it():
    async def steps(client):
        # fastmcp's client follows the task to its end, as claude would
        return (await client.call_tool('long_wait', {'steps': 1})).content[0].text

    assert run(steps) == 'waited 1 steps'


def test_a_tool_not_marked_task_runs_as_an_ordinary_call():
    async def steps(client):
        with pytest.raises(ToolError, match='did not run as a task'):
            await call_tool_task(client, 'ping', {})
        return (await client.call_tool('ping', {})).content[0].text

    assert run(steps) == 'pong'


def test_a_cancelled_task_says_so():
    async def steps(client):
        task = await call_tool_task(client, 'long_wait', {'steps': 20})
        await asyncio.sleep(0.5)
        await task.cancel()
        return (await task.wait(timeout=10)).status

    assert run(steps) == 'cancelled'


def test_without_task_tools_the_gateway_offers_no_tasks():
    cfg = cfg_of(fake('a'))
    gw, _ = gateway.build(cfg, toolkit.parse('servers:\n  a:\n    expose_all: true\n', cfg))
    assert gw.background == ()
    gw, _ = gateway.build(cfg_of(slow()), toolkit.parse(TASKED, cfg_of(slow())))
    assert [b.name for b in gw.background] == ['long_wait']


def test_a_disabled_servers_task_tools_are_left_out():
    cfg = cfg_of(slow(enabled=False))
    gw, _ = gateway.build(cfg, toolkit.parse(TASKED, cfg))
    assert gw.background == ()


def test_task_is_read_from_toolkit_yaml_and_defaults_to_off():
    entries = {e.name: e for e in toolkit.parse(TASKED, cfg_of(slow())).entries()}
    assert entries['long_wait'].task is True
    assert entries['ping'].task is False


def test_tasks_work_over_the_authenticated_http_endpoint():
    ''' as claude.ai reaches the gateway: streamable http, a bearer token, the allow-list on every request '''
    cfg = cfg_of(slow())

    async def go():
        gw, board = gateway.build(cfg, toolkit.parse(TASKED, cfg), auth=auth.AllowListVerifier(StubGithub(), {ME}),
                                  extra_middleware=(AuthMiddleware(auth=auth.allow_list_check({ME})),))
        port = free_port()
        server = await serve_gateway(gw, port)
        try:
            transport = StreamableHttpTransport(f'http://127.0.0.1:{port}/mcp', headers={'Authorization': f'Bearer gh-{ME}'})
            async with Client(transport) as client:
                await wait_for_probes(board)
                task = await call_tool_task(client, 'long_wait', {'steps': 2})
                return client.protocol_version, (await task.result()).content[0].text
        finally:
            server.cancel()
            await asyncio.gather(server, return_exceptions=True)

    version, text = asyncio.run(go())
    assert version == '2026-07-28'
    assert text == 'waited 2 steps'


def test_a_run_longer_than_the_redelivery_timeout_runs_once(tmp_path, monkeypatch):
    ''' docket hands a task that outlives the timeout to a worker again unless the worker renews its claim; a long
    agent run started twice would do everything twice '''
    calls = tmp_path / 'calls'
    monkeypatch.setattr(tasks, 'REDELIVERY', timedelta(milliseconds=300))

    async def steps(client):
        # about 2 seconds: several timeouts over
        task = await call_tool_task(client, 'long_wait', {'steps': 5})
        return (await task.result()).content[0].text

    assert run(steps, servers=(slow(env={'FAKE_CALLS': str(calls)}),)) == 'waited 5 steps'
    assert calls.read_text().splitlines() == ['wait']


LOGGED = TASKED + '''      - source: fail
        task: true
'''


def task_log(caplog) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith('task tool=')]


def test_a_task_logs_how_its_run_ended_but_not_its_result(caplog):
    caplog.set_level(logging.INFO, logger='claudeplay')

    async def steps(client):
        await (await call_tool_task(client, 'long_wait', {'steps': 2})).result()
        try:
            await (await call_tool_task(client, 'fail', {'steps': 4242})).result()
        except Exception:
            pass
        cancelled = await call_tool_task(client, 'long_wait', {'steps': 20})
        await asyncio.sleep(0.5)
        await cancelled.cancel()
        await cancelled.wait(timeout=10)

    run(steps, text=LOGGED)
    ok, error, cancelled = task_log(caplog)
    assert ok.startswith('task tool=long_wait ms=') and ok.endswith('result=ok')
    # 2 steps take 0.8s, so the time is the run's, not the call that made the task
    assert float(ok.split('ms=')[1].split()[0]) >= 700
    assert error.startswith('task tool=fail ms=') and 'result=error' in error
    assert cancelled.startswith('task tool=long_wait ms=') and cancelled.endswith('result=cancelled')
    # the audit log has the arguments of the call that made the task, but no result reaches any log
    assert 'waited 2 steps' not in caplog.text and 'it went wrong' not in caplog.text


def test_an_ordinary_call_to_a_task_tool_is_not_logged_as_a_task(caplog):
    caplog.set_level(logging.INFO, logger='claudeplay')

    async def steps(client):
        return (await client.call_tool('long_wait', {'steps': 1})).content[0].text

    assert run(steps, mode='legacy') == 'waited 1 steps'
    assert task_log(caplog) == []


def test_a_background_tool_whose_server_has_not_started_says_so():
    with pytest.raises(ToolError, match='long_wait is not available'):
        asyncio.run(tasks.Background.named('long_wait').run({}))
