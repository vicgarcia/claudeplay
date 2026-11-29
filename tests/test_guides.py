import asyncio
import json
import sys
from dataclasses import replace
from pathlib import Path

import pytest
from fastmcp import Client

from claudeplay import cli, config, gateway, guides, toolkit

FAKE_OBSIDIAN = str(Path(__file__).parent / 'fake_obsidian.py')

WEEKLY = '''---
description: How the user runs a weekly review.
  Read it when they ask for one.
---

1. read the journal for the last 7 days
2. list what got done
'''
TRIP = '---\ndescription: Planning a trip.\n---\npack light\n'


def write(folder: Path, name: str, text: str) -> Path:
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / name
    path.write_text(text, encoding='utf-8', newline='')
    return path


# the guide file format

def test_a_guide_is_its_description_and_the_text_after_the_yaml_block():
    description, body = guides.parse(WEEKLY, 'weekly-review.md')
    assert description == 'How the user runs a weekly review. Read it when they ask for one.'
    assert body == '1. read the journal for the last 7 days\n2. list what got done'


def test_crlf_and_a_byte_order_mark_are_fine():
    description, body = guides.parse('\ufeff' + TRIP.replace('\n', '\r\n'), 'trip.md')
    assert (description, body) == ('Planning a trip.', 'pack light')


@pytest.mark.parametrize('text, problem', [
    ('pack light\n', 'must start with a yaml block'),
    ('---\ndescription: x\n', 'must start with a yaml block'),
    ('---\n---\nsecret text\n', 'description: Field required'),
    ('---\ndescription: x\nwhen: y\n---\nsecret text\n', 'when: Extra inputs'),
    ('---\n- a list\n---\nsecret text\n', 'must be a mapping'),
    ('---\ndescription: "  "\n---\nsecret text\n', 'description: is empty'),
    ('---\ndescription: x\n---\n\n', 'has no text'),
    ('---\ndescription: [unclosed\n---\nsecret text\n', 'invalid yaml'),
])
def test_a_bad_guide_says_what_is_wrong_and_names_the_file_but_not_its_text(text, problem):
    with pytest.raises(config.ConfigError) as e:
        guides.parse(text, 'trip.md')
    assert problem in str(e.value)
    assert str(e.value).startswith('trip.md:')
    assert 'secret' not in str(e.value)


def test_the_folder_gives_its_md_guides_in_name_order_and_skips_the_rest_with_a_reason(tmp_path):
    folder = tmp_path / 'guides'
    write(folder, 'weekly-review.md', WEEKLY)
    write(folder, 'trip.md', TRIP)
    write(folder, 'notes draft.md', TRIP)
    write(folder, 'Shout.md', TRIP)
    write(folder, 'broken.md', 'no yaml block\n')
    write(folder, 'readme.txt', 'not a guide')
    write(folder / 'sub', 'nested.md', TRIP)
    (folder / 'latin1.md').write_bytes(b'---\ndescription: caf\xe9\n---\ntext\n')
    found, problems = guides.load(folder)
    assert [g.name for g in found] == ['trip', 'weekly-review']
    assert found[0].path == folder / 'trip.md'
    assert sorted(problems) == sorted([
        'Shout.md: skipped, the name must be lowercase letters, digits and hyphens',
        'notes draft.md: skipped, the name must be lowercase letters, digits and hyphens',
        'skipped, broken.md: must start with a yaml block between --- lines, holding its description',
        'skipped, latin1.md: is not utf-8 text',
    ])


def test_no_folder_means_no_guides(tmp_path):
    assert guides.load(tmp_path / 'guides') == ((), ())


def test_the_toolkit_reads_the_guides_folder_next_to_it(tmp_path):
    write(tmp_path, 'toolkit.yaml', '')
    write(tmp_path / 'guides', 'trip.md', TRIP)
    write(tmp_path / 'guides', 'Bad.md', TRIP)
    tk = toolkit.load(tmp_path / 'config.yaml', config.GatewayConfig())
    assert [g.name for g in tk.guides] == ['trip']
    assert len(tk.guide_problems) == 1


def test_read_guide_is_a_reserved_tool_name():
    cfg = config.GatewayConfig(servers=(config.ServerConfig(name='a', command='x'),))
    with pytest.raises(config.ConfigError) as e:
        toolkit.parse('servers:\n  a:\n    tools:\n      - {source: x, name: read_guide}\n', cfg)
    assert 'servers.a.tools.0: the name read_guide is reserved' in str(e.value)


# what claude sees

def guided(tmp_path, cfg=None) -> tuple[config.GatewayConfig, toolkit.Toolkit]:
    folder = tmp_path / 'guides'
    write(folder, 'weekly-review.md', WEEKLY)
    write(folder, 'trip.md', TRIP)
    cfg = cfg or config.GatewayConfig()
    found, _ = guides.load(folder)
    text = 'servers:\n  obsidian:\n    expose_all: true\n' if cfg.servers else ''
    return cfg, replace(toolkit.parse(text, cfg), guides=found)


def run(cfg, tk, steps):
    async def go():
        gw, _ = gateway.build(cfg, tk)
        async with Client(gw, mode='legacy') as client:
            return await steps(client)

    return asyncio.run(go())


def test_read_guide_lists_every_guide_and_takes_only_their_names(tmp_path):
    cfg, tk = guided(tmp_path)

    async def steps(client):
        return {t.name: t for t in await client.list_tools()}

    tool = run(cfg, tk, steps)['read_guide']
    assert tool.description.startswith("Read one of the user's guides")
    assert 'When the user asks for a task that a guide below covers, read that guide first' in tool.description
    assert tool.description.endswith(
        'Guides:\n- trip: Planning a trip.\n'
        '- weekly-review: How the user runs a weekly review. Read it when they ask for one.'
    )
    name = tool.input_schema['properties']['name']
    assert name['enum'] == ['trip', 'weekly-review']
    assert name['description'] == 'the guide to read, from the list above'
    assert tool.input_schema['required'] == ['name']
    assert tool.annotations.read_only_hint is True and tool.annotations.open_world_hint is False
    assert tool.title == 'Read a guide'


def test_read_guide_returns_the_text_read_again_on_every_call(tmp_path):
    cfg, tk = guided(tmp_path)

    async def steps(client):
        first = await client.call_tool('read_guide', {'name': 'trip'})
        write(tmp_path / 'guides', 'trip.md', TRIP.replace('pack light', 'pack lighter'))
        second = await client.call_tool('read_guide', {'name': 'trip'})
        return first.content[0].text, second.content[0].text

    assert run(cfg, tk, steps) == ('pack light', 'pack lighter')


def test_a_guide_removed_or_broken_after_startup_is_a_tool_error(tmp_path):
    cfg, tk = guided(tmp_path)

    async def steps(client):
        (tmp_path / 'guides' / 'trip.md').unlink()
        write(tmp_path / 'guides', 'weekly-review.md', 'no yaml block now')
        removed = await client.call_tool('read_guide', {'name': 'trip'}, raise_on_error=False)
        broken = await client.call_tool('read_guide', {'name': 'weekly-review'}, raise_on_error=False)
        unknown = await client.call_tool('read_guide', {'name': 'nope'}, raise_on_error=False)
        return removed, broken, unknown

    removed, broken, unknown = run(cfg, tk, steps)
    assert removed.is_error and removed.content[0].text == 'the guide trip is no longer there'
    assert broken.is_error and 'claudeplay check' in broken.content[0].text
    assert unknown.is_error


def test_without_guides_there_is_no_read_guide(tmp_path):
    async def steps(client):
        return [t.name for t in await client.list_tools()]

    assert run(config.GatewayConfig(), toolkit.Toolkit(), steps) == ['get_current_timestamp']


def test_read_guide_comes_before_every_backend_tool(tmp_path):
    backend = config.ServerConfig(name='obsidian', command=sys.executable, args=(FAKE_OBSIDIAN,))
    cfg, tk = guided(tmp_path, config.GatewayConfig(servers=(backend,)))

    async def steps(client):
        return [t.name for t in await client.list_tools()]

    names = run(cfg, tk, steps)
    assert names[:2] == ['read_guide', 'get_current_timestamp'] and 'get_todays_date' in names


def test_read_guide_is_left_out_of_a_raw_gateway(tmp_path):
    cfg, tk = guided(tmp_path)

    async def go():
        gw, _ = gateway.build(cfg, tk, raw=True)
        async with Client(gw, mode='legacy') as client:
            return [t.name for t in await client.list_tools()]

    assert asyncio.run(go()) == []


# claudeplay check

def check(tmp_path, capsys) -> str:
    path = write(tmp_path, 'config.yaml', 'servers:\n  a:\n    command: x\n')
    write(tmp_path, 'toolkit.yaml', 'servers:\n  a:\n    expose_all: true\n')
    with pytest.raises(SystemExit) as e:
        cli.main(['--config', str(path), 'check'])
    assert e.value.code == 0
    return capsys.readouterr().out


def test_check_lists_the_guides_and_why_any_was_skipped(tmp_path, capsys):
    write(tmp_path / 'guides', 'trip.md', TRIP)
    write(tmp_path / 'guides', 'long.md', f'---\ndescription: {"word " * 80}\n---\ntext\n')
    write(tmp_path / 'guides', 'broken.md', 'secret text\n')
    out = check(tmp_path, capsys)
    assert f'guides:   {tmp_path / "guides"}\n' in out
    assert '  trip: ok\n' in out
    assert '  long: ok, but its description is over 300 characters' in out
    assert '  skipped, broken.md: must start with a yaml block' in out
    assert 'secret' not in out


def test_check_says_when_there_are_no_guides(tmp_path, capsys):
    assert 'guides:' in check(tmp_path, capsys) and '(none, so read_guide is not offered)' in check(tmp_path, capsys)


def test_tool_call_logs_name_the_guide_tool_but_never_the_text(tmp_path, caplog):
    cfg, tk = guided(tmp_path)

    async def steps(client):
        return await client.call_tool('read_guide', {'name': 'trip'})

    with caplog.at_level('INFO', logger='claudeplay.gateway'):
        run(cfg, tk, steps)
    assert 'tool=read_guide' in caplog.text
    assert 'pack light' not in caplog.text and 'trip' not in json.dumps([r.getMessage() for r in caplog.records if 'tool=' in r.getMessage()])


# the shipped examples

def test_the_example_guides_all_load():
    found, problems = guides.load(Path(__file__).parent.parent / 'guides.example')
    assert problems == ()
    assert [g.name for g in found] == ['reading-list', 'weekly-review']
    assert all(len(g.description) <= guides.LONG_DESCRIPTION for g in found)
