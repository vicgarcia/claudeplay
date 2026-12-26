'''the claudeplay config file (config.yaml): parsing, in-place edits, paths'''

import io
import json
import os
import re
import secrets
import shutil
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, ValidationError
from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

DEFAULT_HOST = '127.0.0.1'
DEFAULT_PORT = 8765
# where the winget/msi install puts it
DEFAULT_CLOUDFLARED = 'C:/Program Files (x86)/cloudflared/cloudflared.exe'

CONFIG_NAME = 'config.yaml'
TOOLKIT_NAME = 'toolkit.yaml'

LOOPBACK = {'127.0.0.1', 'localhost', '::1'}
MIN_KEY_LENGTH = 32


class ConfigError(Exception):
    ''' raised for a bad config; messages name files, keys and variables, never their values '''


def home_dir() -> Path:
    ''' where configuration and credentials live: config, toolkit, status, token store, tunnel credentials '''
    override = os.environ.get('CLAUDEPLAY_HOME')
    return Path(override) if override else Path.home() / '.claudeplay'


def logs_dir() -> Path:
    ''' where logs live, apart from the credentials so a log folder is safe to open and share '''
    override = os.environ.get('CLAUDEPLAY_LOGS')
    if override:
        return Path(override)
    base = os.environ.get('LOCALAPPDATA') or str(Path.home() / '.local' / 'share')
    return Path(base) / 'claudeplay' / 'logs'


def status_path() -> Path:
    return home_dir() / 'status.json'


def default_config_path() -> Path:
    return home_dir() / CONFIG_NAME


def toolkit_path(config_path: Path | None = None) -> Path:
    ''' toolkit.yaml is always read from the same folder as the config it goes with '''
    return (config_path or default_config_path()).parent / TOOLKIT_NAME


def guides_path(config_path: Path | None = None) -> Path:
    ''' the guides folder sits next to toolkit.yaml '''
    return (config_path or default_config_path()).parent / 'guides'


def cloudflared_dir() -> Path:
    return home_dir() / 'cloudflared'


@dataclass(frozen=True)
class ServerConfig:
    ''' one stdio server as written in config.yaml '''
    name: str
    command: str
    args: tuple[str, ...] = ()
    env: dict[str, str] = field(default_factory=dict)
    enabled: bool = True


@dataclass(frozen=True)
class AuthConfig:
    ''' github oauth settings '''
    client_id: str = ''
    client_secret: str = ''
    jwt_signing_key: str = ''
    allowed_user_ids: tuple[int, ...] = ()


@dataclass(frozen=True)
class TunnelConfig:
    ''' a named cloudflare tunnel, run by the tray next to the gateway '''
    name: str
    command: str = DEFAULT_CLOUDFLARED
    enabled: bool = True
    # '' means the one credentials file in ~/.claudeplay/cloudflared
    credentials_file: str = ''


@dataclass(frozen=True)
class GatewayConfig:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    public_base_url: str = ''
    servers: tuple[ServerConfig, ...] = ()
    auth: AuthConfig | None = None
    tunnel: TunnelConfig | None = None
    # local use only: serve without authentication when there is no auth section
    insecure_no_auth: bool = False

    @property
    def base_url(self) -> str:
        return (self.public_base_url or f'http://localhost:{self.port}').rstrip('/')

    @property
    def endpoint_url(self) -> str:
        return f'{self.base_url}/mcp'

    @property
    def public_host(self) -> str:
        ''' the hostname requests arrive with through the tunnel, or '' for local use '''
        return urlsplit(self.public_base_url).hostname or ''

    @property
    def tunnel_enabled(self) -> bool:
        return self.tunnel is not None and self.tunnel.enabled

    def server(self, name: str) -> ServerConfig | None:
        return next((s for s in self.servers if s.name == name), None)


class Model(BaseModel):
    ''' a config section: unknown keys and wrong types are errors, so a typo fails instead of being ignored '''
    model_config = ConfigDict(extra='forbid', strict=True)


class _GatewayModel(Model):
    host: str = DEFAULT_HOST
    port: int = Field(DEFAULT_PORT, ge=1, le=65535)
    public_base_url: str = ''
    insecure_no_auth: bool = False


class _AuthModel(Model):
    client_id: str = ''
    client_secret: str = ''
    jwt_signing_key: str = ''
    allowed_user_ids: list[int] = []


class _TunnelModel(Model):
    name: str = Field(min_length=1)
    command: str = Field(DEFAULT_CLOUDFLARED, min_length=1)
    enabled: bool = True
    credentials_file: str = ''


class _ServerModel(Model):
    command: str = Field(min_length=1)
    args: list[str] = []
    env: dict[str, str] = {}
    enabled: bool = True


class _ConfigModel(Model):
    gateway: _GatewayModel = _GatewayModel()
    auth: _AuthModel | None = None
    tunnel: _TunnelModel | None = None
    servers: dict[str, _ServerModel] = {}


def _yaml(safe: bool = False) -> YAML:
    ''' a round-trip parser, so edits keep comments, key order and quoting; safe gives plain python values '''
    yaml = YAML(typ='safe' if safe else 'rt')
    yaml.preserve_quotes = True
    # never re-wrap long values
    yaml.width = 1 << 20
    return yaml


def load_yaml(text: str, name: str, safe: bool = False) -> Any:
    ''' parse yaml text; a syntax error names the file and line, never the text (it may hold secrets) '''
    try:
        return _yaml(safe).load(text)
    except YAMLError as e:
        mark = getattr(e, 'problem_mark', None)
        where = f' line {mark.line + 1}' if mark is not None else ''
        # a duplicate key's message quotes both values
        problem = 'duplicate key' if type(e).__name__ == 'DuplicateKeyError' else getattr(e, 'problem', None) or 'syntax error'
        raise ConfigError(f'{name}:{where}: invalid yaml ({problem})') from None


def validation_error(name: str, e: ValidationError) -> ConfigError:
    ''' one line per problem: file, key path and what is wrong; pydantic's input values are left out '''
    lines = []
    for err in e.errors(include_url=False, include_context=False, include_input=False):
        path = '.'.join(str(p) for p in err['loc']) or '(top level)'
        lines.append(f'{name}: {path}: {err["msg"]}')
    return ConfigError('\n'.join(lines))


def parse(text: str, name: str = CONFIG_NAME) -> GatewayConfig:
    raw = load_yaml(text, name)
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        raise ConfigError(f'{name}: the top level must be a mapping')
    try:
        model = _ConfigModel.model_validate(raw)
    except ValidationError as e:
        raise validation_error(name, e) from None
    return GatewayConfig(
        host=model.gateway.host,
        port=model.gateway.port,
        public_base_url=model.gateway.public_base_url,
        insecure_no_auth=model.gateway.insecure_no_auth,
        servers=tuple(
            ServerConfig(name=n, command=m.command, args=tuple(m.args), env=dict(m.env), enabled=m.enabled)
            for n, m in model.servers.items()
        ),
        auth=None if model.auth is None else AuthConfig(
            client_id=model.auth.client_id,
            client_secret=model.auth.client_secret,
            jwt_signing_key=model.auth.jwt_signing_key,
            allowed_user_ids=tuple(model.auth.allowed_user_ids),
        ),
        tunnel=None if model.tunnel is None else TunnelConfig(
            name=model.tunnel.name,
            command=model.tunnel.command,
            enabled=model.tunnel.enabled,
            credentials_file=model.tunnel.credentials_file,
        ),
    )


def load(path: Path | None = None) -> GatewayConfig:
    path = path or default_config_path()
    try:
        text = path.read_text(encoding='utf-8')
    except FileNotFoundError:
        raise ConfigError(f'config not found: {path}') from None
    return parse(text, path.name)


def _edit(path: Path, change) -> None:
    ''' apply change(document) to the config file, keeping its comments, formatting and line endings '''
    with open(path, encoding='utf-8', newline='') as f:
        text = f.read()
    newline = '\r\n' if '\r\n' in text else '\n'
    doc = load_yaml(text.replace('\r\n', '\n'), path.name)
    if doc is None:
        doc = {}
    change(doc)
    out = io.StringIO()
    _yaml().dump(doc, out)
    tmp = path.with_suffix('.tmp')
    # write the file back with the line endings it had
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(out.getvalue().replace('\n', newline))
    os.replace(tmp, path)


def _set_value(mapping, key: str, value: bool) -> None:
    ''' set a scalar and keep its end-of-line comment where it was, relative to the value '''
    old = mapping.get(key)
    mapping[key] = value
    comment = getattr(mapping, 'ca', None) and mapping.ca.items.get(key)
    if comment and len(comment) > 2 and comment[2] is not None and isinstance(old, bool):
        # ruamel pins a comment to its column, so a longer or shorter value would shift it
        comment[2].column += len(str(value).lower()) - len(str(old).lower())


def set_enabled(path: Path, name: str, enabled: bool) -> None:
    ''' flip a server's enabled flag in the config file (used by the tray toggles) '''
    def change(doc):
        servers = doc.get('servers') or {}
        if name not in servers:
            raise ConfigError(f'server {name} is not in the config')
        _set_value(servers[name], 'enabled', enabled)
    _edit(path, change)


def ensure_signing_key(path: Path) -> bool:
    ''' write a random jwt_signing_key into the auth section if it is missing or empty; returns True if one was written '''
    written = False

    def change(doc):
        nonlocal written
        auth = doc.get('auth')
        if auth is None or auth.get('jwt_signing_key'):
            return
        auth['jwt_signing_key'] = secrets.token_urlsafe(48)
        written = True

    _edit(path, change)
    return written


def tunnel_credentials(tunnel: TunnelConfig) -> Path:
    ''' the tunnel credentials file: the configured one, else the only .json in ~/.claudeplay/cloudflared '''
    if tunnel.credentials_file:
        path = Path(tunnel.credentials_file)
        if not path.is_file():
            raise ConfigError('tunnel: credentials_file does not exist')
        return path
    found = sorted(cloudflared_dir().glob('*.json'))
    if not found:
        raise ConfigError(f'tunnel: no credentials file (<tunnel-id>.json) in {cloudflared_dir()}')
    if len(found) > 1:
        raise ConfigError(f'tunnel: more than one .json in {cloudflared_dir()}; set tunnel.credentials_file')
    return found[0]


def tunnel_id(credentials: Path) -> str:
    ''' the tunnel's uuid: the file's name if it is one (cloudflared names it that), else its TunnelID field '''
    try:
        return str(uuid.UUID(credentials.stem))
    except ValueError:
        pass
    try:
        found = json.loads(credentials.read_text(encoding='utf-8'))['TunnelID']
        return str(uuid.UUID(str(found)))
    except (OSError, ValueError, KeyError, TypeError):
        raise ConfigError('tunnel: cannot find the tunnel id in the credentials file') from None


def command_found(command: str) -> bool:
    return shutil.which(command) is not None


def check_auth(auth: AuthConfig) -> None:
    ''' raise for sign-in settings the gateway can't run with; an empty signing key is fine, serve generates one '''
    if not auth.client_id or not auth.client_secret:
        raise ConfigError('auth: client_id and client_secret are required')
    if auth.jwt_signing_key and len(auth.jwt_signing_key) < MIN_KEY_LENGTH:
        raise ConfigError(f'auth: jwt_signing_key must be at least {MIN_KEY_LENGTH} characters')
    if not any(i > 0 for i in auth.allowed_user_ids):
        # an empty allow-list would lock everyone out, but a missing one must never mean "allow all"
        raise ConfigError('auth: allowed_user_ids must contain your numeric github user id')


def check_sign_in(cfg: GatewayConfig, insecure: bool = False) -> None:
    ''' raise if the gateway would refuse to serve: bad auth settings, or none where they are required '''
    if cfg.auth is not None:
        check_auth(cfg.auth)
    elif not (insecure or cfg.insecure_no_auth):
        raise ConfigError('no auth section in the config; add one, or set insecure_no_auth: true under gateway for local use')
    elif cfg.host not in LOOPBACK:
        raise ConfigError(f'refusing to serve without authentication on {cfg.host}; use 127.0.0.1')
    elif cfg.tunnel_enabled:
        raise ConfigError('refusing to serve without authentication while a tunnel is enabled')


def problems(cfg: GatewayConfig) -> list[str]:
    ''' what would stop this config from working on this machine, found without starting anything '''
    found = []
    try:
        check_sign_in(cfg)
    except ConfigError as e:
        found.append(str(e))
    found += [f'servers.{s.name}: command not found: {s.command}' for s in cfg.servers if s.enabled and not command_found(s.command)]
    if cfg.tunnel_enabled:
        if not command_found(cfg.tunnel.command):
            found.append(f'tunnel: command not found: {cfg.tunnel.command}')
        try:
            tunnel_id(tunnel_credentials(cfg.tunnel))
        except ConfigError as e:
            found.append(str(e))
        if urlsplit(cfg.public_base_url).scheme != 'https':
            found.append('gateway: public_base_url must be the https address of the tunnel')
    return found


MASK = '********'

# names whose values are secret, matched on the end of a name in snake case: access_token but not max_tokens
_SECRET_NAME = re.compile(
    r'(^|_)(token|secret|password|passwd|pwd|passphrase|(api|access|private|signing|secret)_?key|'
    r'authorization|cookie|credentials?)(_value)?$'
)
# name=value or name: value, but not the scheme of a url
_ASSIGNMENT = re.compile(r'^([\w-]+)(\s*[=:](?!//)\s*)(.+)$', re.DOTALL)


def is_secret_name(name: str) -> bool:
    ''' true for a key, variable or flag that looks like it holds a secret, in snake, kebab or camel case '''
    snake = re.sub(r'(?<=[a-z0-9])(?=[A-Z])', '_', name.strip('-')).replace('-', '_').lower()
    return _SECRET_NAME.search(snake) is not None


def _mask_arg(arg: str) -> str:
    match = _ASSIGNMENT.match(arg)
    if match:
        name, sep, value = match.groups()
        return f'{name}{sep}{MASK if is_secret_name(name) else _mask_arg(value)}'
    # a url can hold a login, or a key in its query string
    arg = re.sub(r'://[^/@\s]+@', f'://{MASK}@', arg)
    return re.sub(r'([?&])([^=&]+)=([^&]*)', lambda m: f'{m[1]}{m[2]}={MASK if is_secret_name(m[2]) else m[3]}', arg)


def mask_args(args: tuple[str, ...]) -> list[str]:
    ''' command-line arguments with the values of secret-looking flags masked: --token x, --token=x, TOKEN=x '''
    out, hide = [], False
    for arg in args:
        out.append(MASK if hide else _mask_arg(arg))
        hide = not hide and arg.startswith('-') and is_secret_name(arg)
    return out


def describe(cfg: GatewayConfig) -> list[str]:
    ''' the effective config as text for debugging, with secrets masked

    env values are always masked; args only where a name says they are secret, so secrets belong in env
    '''
    lines = [f'endpoint: {cfg.endpoint_url}', f'listen:   {cfg.host}:{cfg.port}']
    if cfg.auth is None:
        lines.append('auth:     NONE (insecure_no_auth, local use only)' if cfg.insecure_no_auth else 'auth:     none')
    else:
        lines.append(f'auth:     github client {cfg.auth.client_id or "(missing)"}, allowed ids {list(cfg.auth.allowed_user_ids)}')
        lines.append(f'          client secret {MASK if cfg.auth.client_secret else "(missing)"}, '
                     f'signing key {MASK if cfg.auth.jwt_signing_key else "(missing)"}')
    if cfg.tunnel is None:
        lines.append('tunnel:   none (local only)')
    else:
        lines.append(f'tunnel:   {cfg.tunnel.name} {"enabled" if cfg.tunnel.enabled else "disabled"}, {cfg.tunnel.command}')
        lines.append(f'          credentials {cfg.tunnel.credentials_file or str(cloudflared_dir()) + " (default)"}')
    for s in cfg.servers:
        lines.append(f'server {s.name}: {"enabled" if s.enabled else "disabled"}')
        lines.append(f'  command {s.command}')
        if s.args:
            lines.append(f'  args    {mask_args(s.args)}')
        # env values are where credentials live, so only their names are shown
        if s.env:
            lines.append(f'  env     {", ".join(f"{k}={MASK}" for k in s.env)}')
    return lines
