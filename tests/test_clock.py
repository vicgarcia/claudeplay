import json
from datetime import datetime, timedelta, timezone

import pytest

from claudeplay import cli, clock, config, toolkit

from conftest import session

EASTERN = timezone(timedelta(hours=-5), 'Eastern Standard Time')
INDIA = timezone(timedelta(hours=5, minutes=30), 'India Standard Time')


@pytest.mark.parametrize('now, date, time, offset', [
    (datetime(2026, 11, 29, 14, 32, 5, 123456, tzinfo=EASTERN), '2026-11-29', '2:32 PM', '-05:00'),
    (datetime(2026, 11, 29, 0, 7, tzinfo=EASTERN), '2026-11-29', '12:07 AM', '-05:00'),
    (datetime(2026, 11, 29, 12, 0, tzinfo=EASTERN), '2026-11-29', '12:00 PM', '-05:00'),
    (datetime(2026, 11, 29, 9, 5, tzinfo=INDIA), '2026-11-29', '9:05 AM', '+05:30'),
    (datetime(2026, 11, 29, 9, 5, tzinfo=timezone.utc), '2026-11-29', '9:05 AM', '+00:00'),
])
def test_the_timestamp_gives_the_date_12_hour_time_day_zone_offset_and_iso_to_the_second(now, date, time, offset):
    stamp = clock.format_timestamp(now)
    assert stamp == {
        'date': date,
        'time': time,
        'day_of_week': 'Sunday',
        'timezone': now.tzname(),
        'utc_offset': offset,
        'iso': now.replace(microsecond=0).isoformat(),
    }


def test_the_tool_reads_this_machines_clock():
    before = datetime.now().astimezone()
    stamp = clock.get_current_timestamp()
    after = datetime.now().astimezone()
    assert before.replace(microsecond=0) <= datetime.fromisoformat(stamp['iso']) <= after


def test_the_gateway_always_has_the_clock_even_with_no_servers_or_guides():
    async def steps(client, board):
        return await client.list_tools()

    (tool,) = session(config.GatewayConfig(), steps, toolkit.Toolkit())
    assert tool.name == 'get_current_timestamp'
    assert tool.title == 'Get the current time'
    assert tool.description == clock.DESCRIPTION
    assert tool.description.startswith("The current date and time on the user's laptop.")
    assert tool.input_schema.get('properties', {}) == {}
    assert tool.annotations.read_only_hint is True and tool.annotations.open_world_hint is False


def test_calling_it_returns_the_timestamp():
    async def steps(client, board):
        return await client.call_tool('get_current_timestamp', {})

    result = session(config.GatewayConfig(), steps, toolkit.Toolkit())
    stamp = json.loads(result.content[0].text)
    assert set(stamp) == {'date', 'time', 'day_of_week', 'timezone', 'utc_offset', 'iso'}
    assert stamp['date'] == datetime.now().astimezone().strftime('%Y-%m-%d')


def test_check_says_what_is_built_in(tmp_path, capsys):
    path = tmp_path / 'config.yaml'
    path.write_text('servers:\n  a:\n    command: x\n')
    (tmp_path / 'toolkit.yaml').write_text('servers:\n  a:\n    expose_all: true\n')
    with pytest.raises(SystemExit):
        cli.main(['--config', str(path), 'check'])
    assert 'built in: get_current_timestamp\n' in capsys.readouterr().out
    (tmp_path / 'guides').mkdir()
    (tmp_path / 'guides' / 'trip.md').write_text('---\ndescription: a trip\n---\npack light\n')
    with pytest.raises(SystemExit):
        cli.main(['--config', str(path), 'check'])
    assert 'built in: read_guide (1 guide), get_current_timestamp\n' in capsys.readouterr().out
