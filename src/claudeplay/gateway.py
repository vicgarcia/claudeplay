'''the gateway: one fastmcp server that mounts each enabled stdio server under its name'''

import asyncio
import json
import logging
import os
import shutil
import time
from contextlib import asynccontextmanager
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Callable

from fastmcp import Client, FastMCP
from fastmcp.client.transports import StdioTransport
from fastmcp.server.middleware import Middleware, MiddlewareContext
from fastmcp.server.providers.proxy import FastMCPProxy, ProxyClient

from . import clock, config, guides, tasks, toolkit, winutil

log = logging.getLogger('claudeplay.gateway')

# the handle number of the pipe the tray reads the instructions from; set by the supervisor
INSTRUCTIONS_ENV = 'CLAUDEPLAY_INSTRUCTIONS_HANDLE'

# how long a backend gets to start and list its tools before it is marked failed. uvx backends
# resolve their environment and import everything first, which has taken over 30s; a dead one
# still fails, just later
PROBE_TIMEOUT = 120.0

# tries at replacing status.json while a reader has it open, 20ms apart
REPLACE_ATTEMPTS = 50

# states a single server can be in
DISABLED = 'disabled'
STARTING = 'starting'
OK = 'ok'
FAILED = 'failed'


@dataclass
class ServerStatus:
    name: str
    state: str
    error: str = ''
    tools: int | None = None


class StatusBoard:
    ''' per-server status, mirrored to status.json so the tray can read it without a network call '''

    def __init__(self, path: Path | None, url: str = ''):
        self.path = path
        self.url = url
        self.state = STARTING
        self.servers: dict[str, ServerStatus] = {}

    def set(self, name: str, state: str, error: str = '', tools: int | None = None) -> None:
        self.servers[name] = ServerStatus(name, state, error, tools)
        self.flush()

    def overall(self) -> str:
        ''' running when every enabled server is ok, degraded when any failed, starting while probing '''
        states = [s.state for s in self.servers.values() if s.state != DISABLED]
        if self.state == 'stopped':
            return 'stopped'
        if any(s == STARTING for s in states):
            return STARTING
        if any(s == FAILED for s in states):
            return 'degraded'
        return 'running'

    def stop(self) -> None:
        self.state = 'stopped'
        self.flush()

    def snapshot(self) -> dict[str, Any]:
        return {
            'pid': os.getpid(),
            # set by the supervisor so it can tell this run from a stale file (a venv launcher's pid differs)
            'run_id': os.environ.get('CLAUDEPLAY_RUN_ID', ''),
            'state': self.overall(),
            'url': self.url,
            'updated': time.time(),
            'servers': {n: asdict(s) for n, s in self.servers.items()},
        }

    def flush(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix('.tmp')
            tmp.write_text(json.dumps(self.snapshot(), indent=2), encoding='utf-8')
            # windows refuses to replace a file another process has open, and the tray reads this one every
            # 2 seconds. a lost write can be the last one, leaving the tray on starting, so wait out the read
            for attempt in range(REPLACE_ATTEMPTS):
                try:
                    os.replace(tmp, self.path)
                    break
                except PermissionError:
                    if attempt == REPLACE_ATTEMPTS - 1:
                        raise
                    time.sleep(0.02)
        except OSError as e:
            log.warning('could not write status file: %s', type(e).__name__)


def read_status(path: Path | None = None) -> dict[str, Any] | None:
    ''' the last status snapshot, or None if there is none or it is unreadable '''
    try:
        return json.loads((path or config.status_path()).read_text(encoding='utf-8'))
    except (OSError, json.JSONDecodeError):
        return None


def instructions_pipe() -> Callable[[str], None] | None:
    ''' a sender for the pipe the tray reads the instructions from, if the tray started us with one

    one json string per line, so the tray holds them in memory and nothing is written to disk
    '''
    # popped so the backends, which inherit this environment, don't see a handle that isn't theirs
    handle = os.environ.pop(INSTRUCTIONS_ENV, '')
    if not handle:
        return None
    try:
        out = winutil.open_inherited(int(handle))
    except (OSError, ValueError) as e:
        log.warning('could not open the instructions pipe: %s', type(e).__name__)
        return None

    def send(text: str) -> None:
        try:
            out.write(json.dumps(text) + '\n')
            out.flush()
        except OSError as e:
            # the tray has gone; serving goes on without it
            log.warning('could not send instructions to the tray: %s', type(e).__name__)

    return send


class ToolLogMiddleware(Middleware):
    ''' logs tool name and timing only; arguments and results can hold vault content or secrets '''

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        name = context.message.name
        start = time.perf_counter()
        try:
            result = await call_next(context)
        except Exception as e:
            ms = (time.perf_counter() - start) * 1000
            log.info('tool=%s ms=%.0f result=error type=%s', name, ms, type(e).__name__)
            raise
        ms = (time.perf_counter() - start) * 1000
        log.info('tool=%s ms=%.0f result=ok', name, ms)
        return result


def _check_command(command: str) -> None:
    if shutil.which(command) is None:
        raise config.ConfigError('command not found')


class Gateway(FastMCP):
    ''' the gateway server: a FastMCP whose background tools (tasks.Background) are registered with the task worker

    the worker registers the server's task tools when it starts, and the proxied tools behind them are not known then
    '''
    background: tuple[tasks.Background, ...] = ()

    async def get_tasks(self):
        return [*await super().get_tasks(), *self.background]


def _mount(gw: FastMCP, server: config.ServerConfig) -> FastMCP:
    ''' proxy one stdio server and mount it under its name (tools become <name>_<tool>) '''
    transport = StdioTransport(command=server.command, args=list(server.args), env=server.env or None)
    # the backends run the mcp 1.x sdk, which rejects fastmcp 4's default server/discover handshake
    base = ProxyClient(transport, mode='legacy')

    def client() -> Client:
        # a fresh client per call, as fastmcp's own proxy makes; one made inside a background task relays the
        # backend's progress to the task's status
        relay = tasks.progress_relay()
        return base.new() if relay is None else ProxyClient(transport, mode='legacy', progress_handler=relay)

    proxy = FastMCPProxy(client_factory=client, name=server.name)
    gw.add_provider(proxy, namespace=server.name)
    return proxy


async def _probe(
    name: str,
    proxy: FastMCP,
    board: StatusBoard,
    tk: toolkit.Toolkit | None = None,
    taken: tuple[str, ...] = (),
    on_instructions=None,
) -> None:
    section = (tk.servers.get(name) if tk else None) or toolkit.ServerToolkit()
    try:
        async with asyncio.timeout(PROBE_TIMEOUT):
            async with Client(proxy, mode='legacy') as client:
                tools = await client.list_tools()
                instructions = client.initialize_result.instructions if client.initialize_result else None
    except Exception as e:
        # exception class only: messages can echo command lines
        log.warning('server %s failed to start: %s', name, type(e).__name__)
        board.set(name, FAILED, f'failed to start ({type(e).__name__})')
        return
    if not tools:
        # the proxy swallows backend errors and lists nothing, so an empty list means it never came up
        log.warning('server %s exposed no tools', name)
        board.set(name, FAILED, 'started but exposed no tools')
        return
    # the toolkit names backend tools and arguments, so a rename in a backend is reported here instead of silently dropping the tool
    problems = toolkit.check_backend(name, tools, section.entries, section.expose_all, taken)
    # the backend's own instructions go to claude with the toolkit's additions, so they are known only now
    if on_instructions is not None:
        on_instructions(name, instructions or '')
    if problems:
        for problem in problems:
            log.warning('server %s: toolkit.yaml: %s', name, problem)
        more = f' (and {len(problems) - 1} more)' if len(problems) > 1 else ''
        board.set(name, FAILED, f'toolkit.yaml: {problems[0]}{more}', tools=len(tools))
        return
    log.info('server %s ok, %d tools', name, len(tools))
    board.set(name, OK, tools=len(tools))


def build(
    cfg: config.GatewayConfig,
    tk: toolkit.Toolkit | None = None,
    board: StatusBoard | None = None,
    auth: Any = None,
    extra_middleware: tuple[Middleware, ...] = (),
    raw: bool = False,
    on_instructions: Callable[[str], None] | None = None,
) -> tuple[FastMCP, StatusBoard]:
    ''' build the gateway; a server that cannot be set up is marked failed and the rest still serve

    on_instructions gets the instructions sessions are given ('' for none), now and each time a probe changes them

    by default only the tools listed in the toolkit are visible (with none given, nothing);
    raw=True exposes every backend tool as <server>_<tool>
    '''
    board = board or StatusBoard(None, cfg.endpoint_url)
    tk = tk or toolkit.Toolkit()
    proxies: dict[str, FastMCP] = {}
    backend_instructions: dict[str, str] = {}
    # claudeplay's own tools, listed first: read_guide while there are guides to read, and always the clock
    own = () if raw else (guides.TOOL_NAME,) * bool(tk.guides) + (clock.TOOL_NAME,)
    taken = tuple(e.name for e in tk.entries()) + own

    def learned(name: str, text: str) -> None:
        backend_instructions[name] = text
        if not raw:
            # takes effect for every session that starts from now on
            gw.instructions = tk.instructions_for(cfg, backend_instructions) or None
            if on_instructions is not None:
                on_instructions(gw.instructions or '')

    @asynccontextmanager
    async def lifespan(_server: FastMCP):
        tasks = [asyncio.create_task(_probe(n, p, board, tk, taken, learned)) for n, p in proxies.items()]
        try:
            yield {}
        finally:
            for t in tasks:
                t.cancel()
            board.stop()

    gw = Gateway(
        toolkit.NAME,
        instructions=None if raw else tk.instructions_for(cfg) or None,
        auth=auth,
        lifespan=lifespan,
        middleware=[*extra_middleware, ToolLogMiddleware()],
    )
    if on_instructions is not None:
        on_instructions(gw.instructions or '')
    if not raw:
        for problem in tk.guide_problems:
            log.warning('guide %s', problem)
        if tk.guides:
            gw.add_tool(guides.tool(tk.guides))
            log.info('%d guides: %s', len(tk.guides), ', '.join(g.name for g in tk.guides))
        gw.add_tool(clock.tool())
        # task: true tools of enabled servers; without any, the gateway doesn't offer tasks at all
        enabled = {s.name for s in cfg.servers if s.enabled}
        gw.background = tuple(tasks.Background.named(e.name) for e in tk.entries() if e.task and e.server in enabled)
        if gw.background:
            gw.add_extension(tasks.extension())
            log.info('background tasks: %s', ', '.join(b.name for b in gw.background))
        background = {b.name: b for b in gw.background}
        gw.add_transform(toolkit.Catalog(tk.entries(), tk.passthrough(), tuple(tk.servers), own=own, background=background))

    for server in cfg.servers:
        if not server.enabled:
            board.set(server.name, DISABLED)
            continue
        try:
            _check_command(server.command)
            proxies[server.name] = _mount(gw, server)
        except config.ConfigError as e:
            log.warning('server %s not started: %s', server.name, e)
            board.set(server.name, FAILED, str(e))
            continue
        board.set(server.name, STARTING)
    board.flush()
    return gw, board


def serve(cfg: config.GatewayConfig, tk: toolkit.Toolkit | None = None, auth: Any = None, extra_middleware: tuple[Middleware, ...] = (), raw: bool = False) -> None:
    ''' run the gateway on the configured host and port until the process is stopped '''
    board = StatusBoard(config.status_path(), cfg.endpoint_url)
    gw, board = build(cfg, tk, board=board, auth=auth, extra_middleware=extra_middleware, raw=raw,
                      on_instructions=instructions_pipe())
    log.info('gateway starting on %s:%d', cfg.host, cfg.port)
    # fastmcp leaves Host/Origin checks off by default. with them on, only localhost and the tunnel's
    # hostname get through. the origin is listed because the tunnel reaches us over plain http, so
    # fastmcp's same-origin fallback would not match a browser's https origin on the login pages
    public = bool(cfg.public_host)
    try:
        gw.run(
            transport='http',
            host=cfg.host,
            port=cfg.port,
            show_banner=False,
            host_origin_protection=True,
            allowed_hosts=[cfg.public_host] if public else None,
            allowed_origins=[cfg.base_url] if public else None,
            uvicorn_config={'access_log': False},
        )
    finally:
        board.stop()
