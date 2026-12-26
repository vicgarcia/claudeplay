import asyncio
import json
import logging

import httpx2
import pytest
from conftest import fake, free_port, session, wait_for_probes
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.server.middleware import AuthMiddleware
from test_auth import ME, STRANGER, StubGithub, serve_gateway

from claudeplay import audit, auth, config, gateway, logs


def events(caplog, kind: str | None = None) -> list[dict]:
    found = [json.loads(r.getMessage()) for r in caplog.records if r.name == 'claudeplay.audit']
    return [e for e in found if kind is None or e['event'] == kind]


def test_scrub_redacts_secret_keys_and_cuts_long_strings():
    long = 'x' * (audit.ARG_LIMIT + 1000)
    out = audit.scrub({'text': 'hi', 'api_key': 'k', 'nested': {'password': 'p', 'max_tokens': 5}, 'items': [long]})
    assert out['text'] == 'hi' and out['api_key'] == '[redacted]'
    assert out['nested'] == {'password': '[redacted]', 'max_tokens': 5}
    assert out['items'][0].endswith('...[+1000 chars]') and len(out['items'][0]) < len(long)


def test_scrub_knows_secret_names_in_any_case_style():
    secret = ['accessToken', 'clientSecret', 'private_key', 'apiKey', 'API_KEY', 'x-api-key', 'pwd', 'token_value']
    plain = ['max_tokens', 'token_count', 'key', 'secretary', 'path']
    out = audit.scrub({k: 'v' for k in secret + plain})
    assert [k for k, v in out.items() if v == '[redacted]'] == secret


def test_origin_trusts_cloudflare_only_from_loopback():
    headers = {'cf-connecting-ip': '203.0.113.7', 'cf-ipcountry': 'NL', 'user-agent': 'u' * 500}
    tunneled = audit.origin(headers, '127.0.0.1')
    assert tunneled['ip'] == '203.0.113.7' and tunneled['via'] == 'tunnel' and tunneled['country'] == 'NL'
    assert len(tunneled['ua']) == audit.UA_LIMIT
    # a header from anywhere else is the caller's own claim
    direct = audit.origin(headers, '198.51.100.1')
    assert direct['ip'] == '198.51.100.1' and direct['via'] == 'direct'


def test_tool_calls_are_audited_with_arguments_but_not_results(caplog):
    caplog.set_level(logging.INFO, logger='claudeplay')
    secret = 'my-private-journal-text'

    async def steps(client, board):
        await wait_for_probes(board)
        # echo takes only text, so this call fails in the backend, which the audit line records
        await client.call_tool('a_echo', {'text': secret, 'token': 'tok-123'}, raise_on_error=False)
        return (await client.call_tool('a_ping', {})).content[0].text

    assert session(config.GatewayConfig(servers=(fake('a'),)), steps, raw=True) == 'pong'
    calls = [e for e in events(caplog, 'mcp') if e['method'] == 'tools/call']
    assert [c['tool'] for c in calls] == ['a_echo', 'a_ping']
    assert calls[0]['arguments'] == {'text': secret, 'token': '[redacted]'} and calls[0]['result'] == 'error'
    assert calls[1]['result'] == 'ok'
    assert 'pong' not in caplog.text and 'tok-123' not in caplog.text
    # every message is audited, not only tool calls
    assert {'initialize', 'tools/list'} <= {e['method'] for e in events(caplog, 'mcp')}
    # with the client's name from its own details, not the whole _meta block
    assert all('_meta' not in e.get('params', {}) for e in events(caplog, 'mcp'))
    assert all(e['client'].startswith('fastmcp') for e in events(caplog, 'mcp') if e['method'] == 'initialize')
    # the gateway log keeps its one line per call, without arguments
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith('tool=')]
    assert [line.split()[0] for line in lines] == ['tool=a_echo', 'tool=a_ping']
    assert all(secret not in line for line in lines)


def test_http_requests_are_audited_with_their_origin_and_caller(caplog):
    caplog.set_level(logging.INFO, logger='claudeplay')
    cfg = config.GatewayConfig(servers=(fake('a'),))
    verifier = auth.AllowListVerifier(StubGithub(), {ME})
    tunnel = {'cf-connecting-ip': '203.0.113.7', 'cf-ipcountry': 'NL', 'cf-ray': 'ray-1'}

    async def call(port, bearer):
        headers = {**tunnel, 'Authorization': f'Bearer {bearer}'}
        try:
            async with Client(StreamableHttpTransport(f'http://127.0.0.1:{port}/mcp', headers=headers), mode='legacy') as client:
                await client.list_tools()
        except Exception:
            pass

    async def go():
        gw, _ = gateway.build(cfg, raw=True, auth=verifier, extra_middleware=(AuthMiddleware(auth=auth.allow_list_check({ME})),))
        port = free_port()
        task = await serve_gateway(gw, port)
        try:
            await call(port, f'gh-{ME}')
            await call(port, f'gh-{STRANGER}')
            async with httpx2.AsyncClient() as http:
                await http.get(f'http://127.0.0.1:{port}/auth/callback?code=oauth-code-xyz&state=s', headers=tunnel)
                await http.post(f'http://127.0.0.1:{port}/mcp', headers={'host': 'evil.example', **tunnel})
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())
    # serve_gateway's own readiness check comes straight from localhost
    http = [e for e in events(caplog, 'http') if e.get('ray')]
    assert http and all(e['ip'] == '203.0.113.7' and e['via'] == 'tunnel' and e['country'] == 'NL' for e in http)
    # signed-in requests carry the github id, refused ones their status
    assert any(e['path'] == '/mcp' and e.get('user') == str(ME) and e['status'] < 300 for e in http)
    assert any(e['path'] == '/mcp' and e['status'] == 401 for e in http)
    # requests the host check refuses are logged too, as are oauth paths, without their query strings
    assert any(e.get('host') == 'evil.example' and e['status'] >= 400 for e in http)
    assert any(e['path'] == '/auth/callback' for e in http) and 'oauth-code-xyz' not in caplog.text
    rejected = events(caplog, 'auth')
    assert rejected and rejected[0]['user'] == str(STRANGER) and rejected[0]['ip'] == '203.0.113.7'
    mine = [e for e in events(caplog, 'mcp') if e['method'] == 'tools/list']
    assert mine and all(e['user'] == str(ME) and e['ip'] == '203.0.113.7' for e in mine)
    assert 'Bearer' not in caplog.text and f'gh-{ME}' not in caplog.text


@pytest.fixture
def clean_loggers():
    ''' close whatever logs.setup attached '''
    yield
    for name in ('claudeplay', 'claudeplay.audit', 'fastmcp'):
        logger = logging.getLogger(name)
        for handler in logger.handlers:
            handler.close()
        logger.handlers = []
        logger.propagate = True


def rotating(path):
    handler = logs.RotatingLog(path, maxBytes=2000, backupCount=3, encoding='utf-8')
    handler.setFormatter(logging.Formatter('%(message)s'))
    return handler


def write_lines(handler, start, count):
    for i in range(start, start + count):
        handler.emit(logging.makeLogRecord({'msg': f'{i:04} {"x" * 95}'}))


def lines_in(folder):
    return sorted(line[:4] for f in folder.iterdir() for line in f.read_text(encoding='utf-8').splitlines())


def test_a_log_held_open_elsewhere_loses_no_lines_and_rotates_once_released(tmp_path, monkeypatch):
    path = tmp_path / 'audit.log'
    handler = rotating(path)
    try:
        write_lines(handler, 0, 30)
        assert (tmp_path / 'audit.log.1').exists()
        before = {f.name for f in tmp_path.iterdir()}
        with open(path, encoding='utf-8'):
            write_lines(handler, 30, 100)
            # everything is there, and the older logs were not shifted by the failed attempts
            assert lines_in(tmp_path) == [f'{i:04}' for i in range(130)]
            assert {f.name for f in tmp_path.iterdir()} == before
        monkeypatch.setattr(logs, 'ROTATE_RETRY', 0.0)
        handler._retry_at = 0.0
        write_lines(handler, 130, 1)
        assert path.stat().st_size < 2000
    finally:
        handler.close()


def test_the_tray_and_the_gateway_write_different_files(tmp_path, clean_loggers):
    assert logs.setup(tmp_path, tray=True) == tmp_path / 'tray.log'
    # the tray must not hold the gateway's files open, or they could never rotate
    assert [f.name for f in tmp_path.iterdir()] == ['tray.log']
    assert logs.setup(tmp_path) == tmp_path / 'claudeplay.log'


def test_setup_writes_the_audit_log_to_its_own_file(tmp_path, clean_loggers):
    logs.setup(tmp_path)
    audit.event('http', path='/x')
    logging.getLogger('claudeplay.gateway').info('ops line')
    for handler in logging.getLogger('claudeplay.audit').handlers + logging.getLogger('claudeplay').handlers:
        handler.flush()
    assert json.loads((tmp_path / logs.AUDIT_NAME).read_text(encoding='utf-8'))['path'] == '/x'
    assert '/x' not in (tmp_path / logs.LOG_NAME).read_text(encoding='utf-8')
