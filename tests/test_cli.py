import json
import sys

import pytest

from claudeplay import cli, config

NO_AUTH = '''
servers:
  a:
    command: x
'''
TOOLKIT = 'servers:\n  a:\n    tools:\n      - {source: s, description: d}\n'


@pytest.fixture(autouse=True)
def toolkit_file(tmp_path):
    ''' every config here is tmp_path/config.yaml, so its toolkit is tmp_path/toolkit.yaml '''
    (tmp_path / 'toolkit.yaml').write_text(TOOLKIT)


def test_serve_refuses_without_auth_section(tmp_path, capsys):
    path = tmp_path / 'config.yaml'
    path.write_text(NO_AUTH)
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'serve'])
    assert e.value.code == 2
    assert 'insecure_no_auth' in capsys.readouterr().err
    # the tray discards stderr, so the reason has to be in the log too
    assert 'insecure_no_auth' in (config.logs_dir() / 'claudeplay.log').read_text(encoding='utf-8')


def test_check_reports_servers(tmp_path, capsys):
    path = tmp_path / 'config.yaml'
    servers = {'a': {'command': sys.executable}, 'b': {'command': 'y', 'enabled': False}}
    path.write_text(json.dumps({'gateway': {'insecure_no_auth': True}, 'servers': servers}))
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'check'])
    assert e.value.code == 0
    out = capsys.readouterr().out
    assert 'a: ok' in out and 'b: disabled' in out and 'no problems found' in out


def test_check_finds_what_would_stop_the_gateway_from_working(tmp_path, capsys):
    path = tmp_path / 'config.yaml'
    path.write_text("auth:\n  client_id: ''\n  allowed_user_ids: [0]\ntunnel:\n  name: t\n  command: no-such-cloudflared\n"
                    "servers:\n  a:\n    command: no-such-server\n")
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'check'])
    assert e.value.code == 1
    out = capsys.readouterr().out
    assert 'a: command not found' in out
    for problem in ('client_id', 'no-such-cloudflared', 'no credentials file', 'public_base_url'):
        assert problem in out.split('problems:')[1]


def test_serve_with_unfinished_sign_in_leaves_the_config_alone(tmp_path):
    path = tmp_path / 'config.yaml'
    text = "auth:\n  client_id: ''\n" + NO_AUTH
    path.write_text(text)
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'serve'])
    assert e.value.code == 2 and path.read_text() == text
    assert 'client_id' in (config.logs_dir() / 'claudeplay.log').read_text(encoding='utf-8')


def test_genkey_is_long_and_random(capsys):
    keys = []
    for _ in range(2):
        with pytest.raises(SystemExit):
            cli.main(['genkey'])
        keys.append(capsys.readouterr().out.strip())
    assert keys[0] != keys[1] and len(keys[0]) >= 48


def test_config_switch_allows_no_auth_only_on_loopback(tmp_path, capsys, monkeypatch):
    from claudeplay import gateway
    served = []
    monkeypatch.setattr(gateway, 'serve', lambda cfg, *a, **kw: served.append(cfg))
    path = tmp_path / 'config.yaml'

    path.write_text("gateway:\n  insecure_no_auth: true\n" + NO_AUTH)
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'serve'])
    assert e.value.code == 0 and len(served) == 1

    path.write_text("gateway:\n  host: 0.0.0.0\n  insecure_no_auth: true\n" + NO_AUTH)
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'serve'])
    assert e.value.code == 2 and len(served) == 1
    assert 'refusing' in capsys.readouterr().err


def test_no_auth_is_refused_while_a_tunnel_is_enabled(tmp_path, capsys, monkeypatch):
    from claudeplay import gateway
    served = []
    monkeypatch.setattr(gateway, 'serve', lambda cfg, *a, **kw: served.append(cfg))
    path = tmp_path / 'config.yaml'
    path.write_text("gateway:\n  insecure_no_auth: true\n\ntunnel:\n  name: t\n" + NO_AUTH)
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'serve', '--insecure-no-auth'])
    assert e.value.code == 2 and served == []
    assert 'tunnel' in capsys.readouterr().err
