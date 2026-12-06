import dataclasses
import socket
import sys
import time

import pytest

from claudeplay import config, supervisor, winutil
from claudeplay.supervisor import Supervisor

from conftest import FAKE_SERVER, free_port


def write_config(tmp_path, port: int):
    path = tmp_path / 'config.yaml'
    path.write_text(
        f"gateway:\n  port: {port}\n\n"
        f"servers:\n  a:\n    command: '{sys.executable}'\n    args: ['{FAKE_SERVER}']\n"
        f"  off:\n    command: '{sys.executable}'\n    enabled: false\n"
    )
    (tmp_path / 'toolkit.yaml').write_text('instructions: from the toolkit\nservers:\n  a: {}\n  off: {}\n')
    return path


def wait_for(predicate, timeout=60.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.25)
    return False


@pytest.fixture
def sup(tmp_path):
    port = free_port()
    path = write_config(tmp_path, port)
    s = Supervisor(config.load(path), path, ['--insecure-no-auth'])
    yield s
    s.stop()


def test_start_reports_running_then_stop_frees_the_port(sup):
    assert sup.state() == supervisor.STOPPED
    sup.start()
    assert sup.state() in (supervisor.STARTING, supervisor.RUNNING)
    # starting again is a no-op
    pid = sup._proc.pid
    sup.start()
    assert sup._proc.pid == pid
    assert wait_for(lambda: sup.state() == supervisor.RUNNING), sup.state()
    servers = sup.servers()
    assert servers['a']['state'] == 'ok' and servers['off']['state'] == 'disabled'
    assert winutil.port_in_use(sup.cfg.host, sup.cfg.port)

    sup.stop()
    assert sup.state() == supervisor.STOPPED
    assert wait_for(lambda: not winutil.port_in_use(sup.cfg.host, sup.cfg.port), 10)


def test_the_gateway_sends_its_instructions_over_a_pipe_not_a_file(sup, isolated_home):
    assert sup.instructions() is None
    sup.start()
    # through the venv launcher to the real interpreter, which is what the tray runs
    assert wait_for(lambda: sup.instructions() == 'from the toolkit'), sup.instructions()
    assert not any('instructions' in p.name for p in isolated_home.rglob('*'))
    sup.restart()
    assert wait_for(lambda: sup.instructions() == 'from the toolkit'), sup.instructions()
    sup.stop()
    assert sup.instructions() is None


def test_unexpected_exit_is_reported_as_crashed(sup):
    sup.start()
    assert wait_for(lambda: sup.state() == supervisor.RUNNING), (sup.state(), sup.servers())
    Supervisor.kill_tree(sup._proc.pid)
    assert wait_for(lambda: sup.state() == supervisor.CRASHED, 10)
    # the pipe ends with the gateway, so there are no instructions to show
    assert wait_for(lambda: sup._instructions is None, 10) and sup.instructions() is None


def test_start_refuses_when_port_is_taken_and_names_the_owner(tmp_path):
    with socket.socket() as blocker:
        blocker.bind(('127.0.0.1', 0))
        blocker.listen()
        port = blocker.getsockname()[1]
        path = write_config(tmp_path, port)
        s = Supervisor(config.load(path), path, ['--insecure-no-auth'])
        with pytest.raises(supervisor.PortInUse) as e:
            s.start()
        assert str(port) in str(e.value)
        assert 'pid' in e.value.owner
        assert s.state() == supervisor.STOPPED


def test_stale_status_file_from_another_process_is_ignored(sup):
    config.status_path().parent.mkdir(parents=True, exist_ok=True)
    config.status_path().write_text('{"pid": 1, "state": "running", "servers": {}}')
    assert sup.state() == supervisor.STOPPED
    assert sup.snapshot() is None


SLEEPER = [sys.executable, '-c', 'import time; time.sleep(120)']


def tunnel_sup(tmp_path, monkeypatch, command=None):
    ''' a supervisor whose "cloudflared" is a sleeping python process (or a given command)

    the tunnel is only in the supervisor's config, not the file: the gateway child refuses no-auth with a tunnel
    '''
    path = write_config(tmp_path, free_port())
    cfg = dataclasses.replace(config.load(path), tunnel=config.TunnelConfig(name='claudeplay'))
    s = Supervisor(cfg, path, ['--insecure-no-auth'])
    monkeypatch.setattr(s, 'tunnel_command', lambda: command or SLEEPER)
    return s


TUNNEL_ID = '123e4567-e89b-12d3-a456-426614174000'


def test_tunnel_command_runs_the_tunnel_by_id_with_its_credentials_and_no_cert(tmp_path, isolated_home):
    creds = isolated_home / 'cloudflared' / f'{TUNNEL_ID}.json'
    creds.parent.mkdir(parents=True)
    creds.write_text('{}')
    path = tmp_path / 'config.yaml'
    path.write_text("gateway:\n  port: 9999\n\ntunnel:\n  name: claudeplay\n  command: cf.exe\n")
    cmd = Supervisor(config.load(path), path).tunnel_command()
    assert cmd[0] == 'cf.exe' and cmd[1] == 'tunnel' and '--no-autoupdate' in cmd
    assert cmd[cmd.index('run'):] == ['run', '--credentials-file', str(creds), '--url', 'http://127.0.0.1:9999', TUNNEL_ID]
    # cert.pem is only needed to look a tunnel up by name, and logging goes through our own file handle
    assert '--origincert' not in cmd and '--logfile' not in cmd


def test_tunnel_without_credentials_is_down_and_leaves_the_gateway_running(tmp_path):
    path = write_config(tmp_path, free_port())
    cfg = dataclasses.replace(config.load(path), tunnel=config.TunnelConfig(name='claudeplay'))
    s = Supervisor(cfg, path, ['--insecure-no-auth'])
    try:
        s.start()
        assert s.alive() and s.tunnel_state() == supervisor.TUNNEL_DOWN
    finally:
        s.stop()


def test_tunnel_output_goes_to_the_log_file_stdout_and_stderr(tmp_path, monkeypatch, isolated_logs):
    s = tunnel_sup(tmp_path, monkeypatch, command=[sys.executable, '-c', "import sys; print('out-line'); print('err-line', file=sys.stderr)"])
    try:
        s.start()
        log_file = isolated_logs / 'cloudflared.log'
        assert wait_for(lambda: log_file.exists() and 'err-line' in log_file.read_text() and 'out-line' in log_file.read_text(), 10)
    finally:
        s.stop()


def test_a_big_tunnel_log_is_moved_aside_on_start_and_a_small_one_is_kept(tmp_path):
    log_file = tmp_path / 'cloudflared.log'
    log_file.write_text('x' * 10)
    Supervisor.rotate_tunnel_log(log_file)
    assert log_file.read_text() == 'x' * 10 and not (tmp_path / 'cloudflared.log.1').exists()
    log_file.write_text('y' * (supervisor.TUNNEL_LOG_LIMIT + 1))
    (tmp_path / 'cloudflared.log.1').write_text('old')
    Supervisor.rotate_tunnel_log(log_file)
    assert not log_file.exists()
    assert (tmp_path / 'cloudflared.log.1').read_text().startswith('yyy')
    # nothing to rotate is fine
    Supervisor.rotate_tunnel_log(log_file)


def test_tunnel_starts_with_the_gateway_is_restarted_when_it_dies_and_stops_with_it(tmp_path, monkeypatch):
    s = tunnel_sup(tmp_path, monkeypatch)
    try:
        assert s.tunnel_state() == supervisor.TUNNEL_OFF
        s.start()
        assert s.tunnel_state() == supervisor.TUNNEL_UP
        assert wait_for(lambda: s.state() == supervisor.RUNNING), s.state()
        first = s._tunnel.pid
        Supervisor.kill_tree(first)
        assert wait_for(lambda: s.tunnel_state() == supervisor.TUNNEL_DOWN, 10)
        assert s.state() == supervisor.DEGRADED
        # within the retry interval nothing happens
        s.check_tunnel()
        assert s.tunnel_state() == supervisor.TUNNEL_DOWN
        monkeypatch.setattr(supervisor, 'TUNNEL_RETRY_SECONDS', 0.0)
        s.check_tunnel()
        assert s.tunnel_state() == supervisor.TUNNEL_UP and s._tunnel.pid != first
        assert s.state() == supervisor.RUNNING
        second = s._tunnel.pid
        s.stop()
        assert s.tunnel_state() == supervisor.TUNNEL_OFF and s.state() == supervisor.STOPPED
        assert wait_for(lambda: not winutil.pid_alive(second), 10)
    finally:
        s.stop()


def test_missing_cloudflared_leaves_the_gateway_running(tmp_path, monkeypatch):
    s = tunnel_sup(tmp_path, monkeypatch, command=[str(tmp_path / 'no-such-cloudflared.exe')])
    try:
        s.start()
        assert s.alive() and s.tunnel_state() == supervisor.TUNNEL_DOWN
        assert wait_for(lambda: s.state() == supervisor.DEGRADED), s.state()
    finally:
        s.stop()


def test_gateway_accepts_the_public_host_and_rejects_others(tmp_path, monkeypatch):
    import urllib.error
    import urllib.request
    # no [tunnel] here: only the Host check is under test
    port = free_port()
    path = write_config(tmp_path, port)
    path.write_text(path.read_text().replace('gateway:\n', 'gateway:\n  public_base_url: https://cp-test.example.net\n'))
    s = Supervisor(config.load(path), path, ['--insecure-no-auth'])
    try:
        s.start()
        assert wait_for(lambda: s.state() == supervisor.RUNNING), s.state()

        def status(host):
            req = urllib.request.Request(f'http://127.0.0.1:{port}/mcp', headers={'Host': host, 'Accept': 'text/event-stream'})
            try:
                with urllib.request.urlopen(req, timeout=10) as r:
                    return r.status
            except urllib.error.HTTPError as e:
                return e.code

        assert status('elsewhere.example.net') == 421
        assert status('cp-test.example.net') != 421
        assert status(f'localhost:{port}') != 421
    finally:
        s.stop()
