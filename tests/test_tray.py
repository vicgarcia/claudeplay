import socket
import subprocess
import sys
import time
import uuid

import pytest

from claudeplay import autostart, config, supervisor, tray, winutil


class StubSupervisor:
    ''' enough of Supervisor for the tray to drive, with no processes '''

    def __init__(self):
        self.calls = []
        self._alive = False
        self.status = {}

    def alive(self):
        return self._alive

    def state(self):
        return supervisor.RUNNING if self._alive else supervisor.STOPPED

    def servers(self):
        return self.status

    def tunnel_state(self):
        return supervisor.TUNNEL_OFF

    def instructions(self):
        return 'top level' if self._alive else None

    def check_tunnel(self):
        pass

    def start(self):
        self.calls.append('start')
        self._alive = True

    def stop(self):
        self.calls.append('stop')
        self._alive = False

    def restart(self):
        self.calls.append('restart')
        self._alive = True


@pytest.fixture
def app(tmp_path):
    path = tmp_path / 'config.yaml'
    path.write_text("servers:\n  obsidian:\n    command: o.exe\n  pinboard:\n    command: p.exe\n    enabled: false\n")
    sup = StubSupervisor()
    sup.cfg = None
    app = tray.TrayApp(sup, config.load(path), path)
    yield app
    # pystray names the window class after the icon's address and removes it only once the icon has run, so
    # a later icon at the same address would fail to register its own
    app.icon._unregister_class(app.icon._atom)


def disc_colour(image):
    ''' the commonest opaque colour other than the white sparkle '''
    colours = image.getcolors(64 * 64)
    return max((c for c in colours if c[1][3] == 255 and c[1][:3] != (255, 255, 255)), key=lambda c: c[0])[1][:3]


def test_icon_color_follows_state():
    seen = {}
    for state, color in tray.COLORS.items():
        image = tray.make_icon(state)
        assert image.size == (64, 64)
        seen[state] = disc_colour(image)
    assert len(set(seen.values())) == len(tray.COLORS)
    assert seen[supervisor.RUNNING] == (0x2e, 0xa0, 0x43)


def test_icon_has_a_white_sparkle_on_the_disc():
    colours = tray.make_icon(supervisor.RUNNING).getcolors(64 * 64)
    assert sum(n for n, c in colours if c == (255, 255, 255, 255)) > 100


def test_unknown_state_falls_back_to_stopped_colour():
    assert disc_colour(tray.make_icon('weird')) == disc_colour(tray.make_icon(supervisor.STOPPED))


def test_server_label_shows_state_or_error():
    servers = {'a': {'state': 'ok', 'error': ''}, 'b': {'state': 'failed', 'error': 'command not found'}}
    assert tray.server_label('a', servers) == 'a: ok'
    assert tray.server_label('b', servers) == 'b: command not found'
    assert tray.server_label('c', servers) == 'c'


def test_menu_has_the_required_controls(app):
    labels = [item.text for item in app.build_menu().items if item.text]
    for expected in ('Start', 'Stop', 'Restart', 'Servers', 'Copy connector URL', 'Open config folder',
                     'Show instructions', 'Quit'):
        assert expected in labels
    assert not any('kill' in label.lower() for label in labels)


def test_start_and_stop_are_mutually_visible(app):
    items = {i.text: i for i in app.build_menu().items if i.text and i.text != 'Servers'}
    assert items['Start'].visible and not items['Stop'].visible
    app.sup.start()
    assert not items['Start'].visible and items['Stop'].visible


def test_toggle_server_persists_and_restarts_only_when_running(app):
    assert app.server_enabled('obsidian') and not app.server_enabled('pinboard')
    app.toggle_server('pinboard')
    assert app.server_enabled('pinboard')
    assert config.load(app.config_path).server('pinboard').enabled is True
    assert app.sup.cfg is app.cfg
    assert app.sup.calls == []

    app.sup.start()
    app.toggle_server('obsidian')
    assert not app.server_enabled('obsidian')
    saved = config.load(app.config_path)
    assert saved.server('pinboard').enabled is True and saved.server('obsidian').enabled is False
    assert app.sup.calls == ['start', 'restart']


def test_a_restart_that_fails_says_so(app, monkeypatch):
    notes = []
    monkeypatch.setattr(app, 'notify', notes.append)

    def fail():
        raise PermissionError

    monkeypatch.setattr(app.sup, 'restart', fail)
    app.restart()
    assert notes == ['could not start gateway (PermissionError)']


def test_the_tray_explains_unfinished_sign_in_instead_of_crashing_the_gateway(tmp_path, monkeypatch):
    shown = []
    monkeypatch.setattr(tray, 'message_box', shown.append)
    monkeypatch.setattr(tray, 'MUTEX_NAME', f'claudeplay-test-{uuid.uuid4().hex}')
    path = tmp_path / 'config.yaml'
    path.write_text("auth:\n  client_id: ''\n")
    (tmp_path / 'toolkit.yaml').write_text('')
    assert tray.run(path) == 2
    assert len(shown) == 1 and 'client_id' in shown[0]


def test_copy_url_uses_the_connector_endpoint(app, monkeypatch):
    copied = []
    monkeypatch.setattr(winutil, 'copy_to_clipboard', copied.append)
    app.copy_url()
    assert copied == ['http://localhost:8765/mcp']


def test_open_config_folder_and_open_logs_folder_open_different_folders(app, monkeypatch, isolated_home, isolated_logs):
    opened = []
    monkeypatch.setattr(tray.os, 'startfile', opened.append, raising=False)
    app.open_config_folder()
    app.open_logs_folder()
    assert opened == [isolated_home, isolated_logs]
    assert isolated_home != isolated_logs and all(p.is_dir() for p in opened)


def test_show_instructions_opens_a_window_on_what_the_gateway_sent(app, monkeypatch):
    shown, notes = [], []
    monkeypatch.setattr(tray.viewer, 'show', lambda text, title: shown.append((text, title)))
    monkeypatch.setattr(app, 'notify', notes.append)
    item = next(i for i in app.build_menu().items if i.text == 'Show instructions')
    assert not item.enabled
    app.show_instructions()
    assert shown == [] and len(notes) == 1
    app.sup.start()
    assert item.enabled
    app.show_instructions()
    assert shown == [('top level', 'claudeplay: instructions')]


def test_single_instance_guard():
    name = f'claudeplay-test-{uuid.uuid4().hex}'
    first = winutil.SingleInstance(name)
    second = winutil.SingleInstance(name)
    assert first.acquired and not second.acquired
    first.release()
    second.release()
    third = winutil.SingleInstance(name)
    assert third.acquired
    third.release()


def test_port_owner_names_this_process():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        s.listen()
        port = s.getsockname()[1]
        assert winutil.port_in_use('127.0.0.1', port)
        assert 'python' in winutil.port_owner(port).lower()
    assert winutil.port_owner(1) == 'an unknown process'


def test_autostart_install_replaces_an_old_shortcut_entirely_and_uninstalls(tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDEPLAY_STARTUP_DIR', str(tmp_path / 'startup'))
    assert not autostart.is_installed()
    # an old shortcut that launched pythonw with arguments
    link = autostart.shortcut_path()
    link.parent.mkdir()
    old = tmp_path / 'old' / 'pythonw.exe'
    old.parent.mkdir()
    old.write_bytes(b'')
    winutil.run_hidden(['powershell', '-NoProfile', '-Command',
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); $s.TargetPath = '{old}'; $s.Arguments = '-m claudeplay tray'; $s.Save()"])
    target = tmp_path / 'bin' / 'claudeplay-tray.exe'
    target.parent.mkdir()
    target.write_bytes(b'')
    assert autostart.install(target) == link and autostart.is_installed()
    shortcut = winutil.run_hidden(['powershell', '-NoProfile', '-Command',
        f"$s = (New-Object -ComObject WScript.Shell).CreateShortcut('{link}'); $s.TargetPath + '|' + $s.Arguments"]).stdout.strip()
    assert shortcut == f'{target}|'
    assert autostart.uninstall() is True
    assert not autostart.is_installed()
    assert autostart.uninstall() is False


def test_autostart_refuses_missing_target(tmp_path, monkeypatch):
    monkeypatch.setenv('CLAUDEPLAY_STARTUP_DIR', str(tmp_path / 'startup'))
    with pytest.raises(FileNotFoundError):
        autostart.install(tmp_path / 'missing.exe')
    assert not autostart.is_installed()


JOB_PARENT = '''
import subprocess, sys, time
from claudeplay import winutil
job = winutil.KillOnCloseJob()
assert job.active
child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(120)'])
print(child.pid, flush=True)
time.sleep(120)
'''


def test_kill_on_close_job_takes_children_down_with_the_parent():
    parent = subprocess.Popen([sys.executable, '-c', JOB_PARENT], stdout=subprocess.PIPE, text=True)
    try:
        child_pid = int(parent.stdout.readline())
        assert winutil.pid_alive(child_pid)
        # kill only the parent (no /T): the job, not the process tree, must take the child
        winutil.run_hidden(['taskkill', '/PID', str(parent.pid), '/F'])
        parent.wait(timeout=10)
        for _ in range(40):
            if not winutil.pid_alive(child_pid):
                break
            time.sleep(0.25)
        assert not winutil.pid_alive(child_pid)
    finally:
        parent.kill()
        parent.stdout.close()
