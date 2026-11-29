'''guides: markdown files in the guides folder next to toolkit.yaml, which claude reads on demand through read_guide

each guide is one file, <name>.md, that starts with a yaml block holding its description:

    ---
    description: what the guide covers, and when to read it
    ---
    the guide itself, in markdown

the names and descriptions are read when the gateway starts and listed in read_guide's description; a guide's
text is read again on every call, so edits to it apply without a restart
'''

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Literal

from fastmcp.exceptions import ToolError
from fastmcp.tools import Tool
from mcp.types import ToolAnnotations
from pydantic import Field, ValidationError

from . import config

TOOL_NAME = 'read_guide'
FOLDER_NAME = 'guides'

# a description longer than this costs context in every session, since read_guide's description lists them all
LONG_DESCRIPTION = 300

_NAME = re.compile(r'^[a-z0-9]+(?:-[a-z0-9]+)*$')
# the yaml block: a --- line, the yaml, a closing --- line, then the guide
_FRONT = re.compile(r'\A---[ \t]*\r?\n(?P<meta>.*?)^---[ \t]*(?:\r?\n|\Z)(?P<body>.*)\Z', re.DOTALL | re.MULTILINE)

DESCRIPTION = '''Read one of the user's guides: instructions for a task they do with these tools, or details the tools themselves don't give.

When the user asks for a task that a guide below covers, read that guide first and follow it, together with the tools' own descriptions. Don't read a guide the task doesn't need.

Returns the guide's text, in markdown.

Guides:
'''


@dataclass(frozen=True)
class Guide:
    name: str
    description: str
    path: Path


class _GuideModel(config.Model):
    description: str = Field(min_length=1)


def parse(text: str, name: str) -> tuple[str, str]:
    ''' the description and the text of a guide file; errors name the file, never its content '''
    match = _FRONT.match(text.removeprefix('﻿'))
    if match is None:
        raise config.ConfigError(f'{name}: must start with a yaml block between --- lines, holding its description')
    raw = config.load_yaml(match['meta'], name, safe=True)
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise config.ConfigError(f'{name}: the yaml block must be a mapping')
    try:
        model = _GuideModel.model_validate(raw)
    except ValidationError as e:
        raise config.validation_error(name, e) from None
    description = ' '.join(model.description.split())
    if not description:
        raise config.ConfigError(f'{name}: description: is empty')
    body = match['body'].strip()
    if not body:
        raise config.ConfigError(f'{name}: has no text after the yaml block')
    return description, body


def read(path: Path) -> tuple[str, str]:
    ''' parse the guide file at path '''
    try:
        text = path.read_text(encoding='utf-8')
    except UnicodeDecodeError:
        raise config.ConfigError(f'{path.name}: is not utf-8 text') from None
    except OSError as e:
        raise config.ConfigError(f"{path.name}: can't be read ({e.strerror})") from None
    return parse(text, path.name)


def load(folder: Path) -> tuple[tuple[Guide, ...], tuple[str, ...]]:
    ''' the guides in folder, in name order, and a problem for each file that was skipped

    only *.md files directly in the folder count; a missing folder has no guides
    '''
    if not folder.is_dir():
        return (), ()
    found, problems = [], []
    for path in sorted(folder.iterdir(), key=lambda p: p.name):
        if path.suffix.lower() != '.md' or not path.is_file():
            continue
        if not _NAME.match(path.stem):
            problems.append(f'{path.name}: skipped, the name must be lowercase letters, digits and hyphens')
            continue
        try:
            description, _ = read(path)
        except config.ConfigError as e:
            problems.append(f'skipped, {e}')
            continue
        found.append(Guide(path.stem, description, path))
    return tuple(found), tuple(problems)


def description_for(guides: tuple[Guide, ...]) -> str:
    return DESCRIPTION + '\n'.join(f'- {g.name}: {g.description}' for g in guides)


def tool(guides: tuple[Guide, ...]) -> Tool:
    ''' read_guide, whose name argument takes only the guides found at startup '''
    by_name = {g.name: g for g in guides}
    GuideName = Literal[tuple(by_name)]  # noqa: N806

    def read_guide(name: Annotated[GuideName, Field(description='the guide to read, from the list above')]) -> str:
        guide = by_name[name]
        if not guide.path.is_file():
            raise ToolError(f'the guide {name} is no longer there')
        try:
            _, body = read(guide.path)
        except config.ConfigError:
            raise ToolError(f"the guide {name} can't be read; claudeplay check says why") from None
        return body

    return Tool.from_function(
        read_guide,
        name=TOOL_NAME,
        title='Read a guide',
        description=description_for(guides),
        annotations=ToolAnnotations(title='Read a guide', read_only_hint=True, open_world_hint=False),
        output_schema=None,
    )
