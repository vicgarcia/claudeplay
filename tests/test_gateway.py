import json
import logging
import sys
import threading

from claudeplay import config, gateway

from conftest import fake, session, wait_for_probes


def cfg_of(*servers: config.ServerConfig) -> config.GatewayConfig:
    return config.GatewayConfig(servers=tuple(servers))


def run(cfg, environ=None, calls=()):
    ''' a raw gateway once its probes finish: (tool names, board, call results, overall state) '''
    async def steps(client, board):
        await wait_for_probes(board)
        names = sorted(t.name for t in await client.list_tools())
        results = [(await client.call_tool(n, a)).content[0].text for n, a in calls]
        return names, board, results, board.overall()

    board = gateway.StatusBoard(config.status_path(), cfg.endpoint_url)
    return session(cfg, steps, raw=True, board=board, environ=environ)


def test_tools_are_prefixed_by_server_even_with_only_one():
    names, board, _, overall = run(cfg_of(fake('alpha')))
    assert names == ['alpha_echo', 'alpha_ping']
    assert board.servers['alpha'].state == gateway.OK and board.servers['alpha'].tools == 2
    assert overall == 'running'
    names, _, results, _ = run(cfg_of(fake('a'), fake('b')), calls=[('b_ping', {})])
    assert names == ['a_echo', 'a_ping', 'b_echo', 'b_ping'] and results == ['pong']


def test_disabled_servers_are_skipped_and_not_expanded():
    pinboard = config.ServerConfig(name='pinboard', command='${NOT_SET_ANYWHERE}', enabled=False)
    names, board, _, overall = run(cfg_of(fake('a'), pinboard))
    assert names == ['a_echo', 'a_ping']
    assert board.servers['pinboard'].state == gateway.DISABLED and overall == 'running'


def test_a_server_that_cannot_start_fails_alone_and_says_why():
    unset = config.ServerConfig(name='unset', command=sys.executable, env={'K': '${NOPE_NOT_SET}'})
    missing = config.ServerConfig(name='missing', command='C:/definitely/not/here.exe')
    dies = config.ServerConfig(name='dies', command=sys.executable, args=('-c', 'raise SystemExit(1)'))
    names, board, _, overall = run(cfg_of(unset, missing, fake('good'), dies), environ={})
    assert names == ['good_echo', 'good_ping']
    assert board.servers['good'].state == gateway.OK
    assert board.servers['unset'].error == 'environment variable NOPE_NOT_SET is not set'
    assert board.servers['missing'].error == 'command not found'
    assert {board.servers[n].state for n in ('unset', 'missing', 'dies')} == {gateway.FAILED}
    assert overall == 'degraded'


def test_slow_backend_is_failed_only_after_the_probe_timeout(monkeypatch):
    # uvx backends have taken over 30s to start, so the real limit must leave plenty of room
    assert gateway.PROBE_TIMEOUT >= 120
    slow = fake('slow', env={'FAKE_STARTUP_DELAY': '1'})
    _, board, _, _ = run(cfg_of(slow))
    assert board.servers['slow'].state == gateway.OK
    # a backend still silent at the limit is failed, not waited on forever
    monkeypatch.setattr(gateway, 'PROBE_TIMEOUT', 0.3)
    _, board, _, _ = run(cfg_of(slow))
    assert board.servers['slow'].state == gateway.FAILED
    assert board.servers['slow'].error == 'failed to start (TimeoutError)'


def test_status_file_written_and_has_no_secrets():
    secret = 'sekrit-value-123'
    run(cfg_of(fake('a', env={'TOKEN': '${TOK}'})), environ={'TOK': secret})
    text = config.status_path().read_text()
    assert json.loads(text)['servers']['a']['state'] == 'ok'
    assert secret not in text


def test_a_status_write_waits_out_a_reader_holding_the_file(monkeypatch):
    board = gateway.StatusBoard(config.status_path())
    board.set('a', gateway.STARTING)
    reader = config.status_path().open()
    threading.Timer(0.2, reader.close).start()
    board.set('a', gateway.OK)
    assert gateway.read_status()['servers']['a']['state'] == 'ok'
    # without the wait, the write is lost while the reader has the file open
    monkeypatch.setattr(gateway, 'REPLACE_ATTEMPTS', 1)
    with config.status_path().open():
        board.set('a', gateway.FAILED, 'x')
    assert gateway.read_status()['servers']['a']['state'] == 'ok'


def test_tool_calls_are_logged_with_name_and_timing_but_not_arguments(caplog):
    caplog.set_level(logging.INFO, logger='claudeplay')
    secret = 'my-private-journal-text'
    _, _, results, _ = run(cfg_of(fake('a')), calls=[('a_echo', {'text': secret})])
    assert results == [secret]
    lines = [r.getMessage() for r in caplog.records if r.getMessage().startswith('tool=')]
    assert len(lines) == 1
    assert lines[0].startswith('tool=a_echo ms=') and 'result=ok' in lines[0]
    assert secret not in caplog.text


def test_status_overall_states():
    board = gateway.StatusBoard(None)
    board.set('a', gateway.STARTING)
    assert board.overall() == 'starting'
    board.set('a', gateway.OK)
    board.set('b', gateway.DISABLED)
    assert board.overall() == 'running'
    board.set('c', gateway.FAILED, 'x')
    assert board.overall() == 'degraded'
    board.stop()
    assert board.overall() == 'stopped'
