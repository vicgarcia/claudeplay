'''background tasks: a tool marked task: true in toolkit.yaml answers claude with a task and runs in the gateway

claude.ai gives a connector's tool call about four minutes. a task-capable client (one that sends the tasks extension,
io.modelcontextprotocol/tasks, on the 2026-07-28 protocol) instead gets a task id at once, then polls for the status
and the result. the gateway runs the call in fastmcp-tasks' in-memory worker and waits on the backend over stdio
however long it takes, so the backend needs no task support of its own. other clients get an ordinary call.

fastmcp's proxies refuse tasks, so each task tool is a Background tool of the gateway's own that forwards to the
presented proxied tool. it has to exist when the gateway starts, because the worker registers task tools then,
before any backend has listed its tools; it takes the backend tool's schema and text once the toolkit presents it.
'''

import asyncio
import logging
import time
from datetime import timedelta
from typing import Any

from docket.dependencies import current_execution
from fastmcp.exceptions import ToolError
from fastmcp.tools import Tool
from fastmcp.tools.base import ToolResult
from fastmcp.utilities.tasks import TaskConfig
from fastmcp_tasks import TasksExtension
from pydantic import PrivateAttr

from . import audit

log = logging.getLogger('claudeplay.tasks')

# how long a task and its result are kept, from when it starts; claude asks for a finished result to be kept an
# hour, and a result left unread costs only memory
KEEP = timedelta(hours=24)

# how often claude is told to ask for the status
POLL = timedelta(seconds=5)

# a task not finished within this is handed to a worker again, unless its worker keeps renewing its claim, which
# docket does four times a period while the task runs. a run longer than this must still run once (a test holds
# docket to that), or a long agent run would start twice
REDELIVERY = timedelta(minutes=5)


def extension() -> TasksExtension:
    ''' the tasks extension, in memory: the gateway is one process, so it needs no redis '''
    return TasksExtension(url='memory://', execution_ttl=KEEP, redelivery_timeout=REDELIVERY)


class Background(Tool):
    ''' a toolkit tool that runs as a task when the client can take one, and as an ordinary call otherwise

    until its backend has been listed it has no schema, and a call is an error naming the tool
    '''
    task_config: TaskConfig = TaskConfig(mode='optional', poll_interval=POLL)
    _target: Tool | None = PrivateAttr(default=None)

    @classmethod
    def named(cls, name: str) -> 'Background':
        return cls(name=name, parameters={'type': 'object', 'properties': {}})

    def adopt(self, presented: Tool) -> 'Background':
        ''' take the presented backend tool's schema and text, and call it from now on '''
        self.title = presented.title
        self.description = presented.description
        self.parameters = presented.parameters
        self.output_schema = presented.output_schema
        self.annotations = presented.annotations
        self._target = presented
        return self

    async def run(self, arguments: dict[str, Any], context: Any = None) -> ToolResult:
        if self._target is None:
            raise ToolError(f'{self.name} is not available: its server has not started')
        if _execution() is None:
            # an ordinary call, which the gateway's tool-call log already times
            return await self._target.run(arguments)
        # the tool-call log sees only the call that made the task, which answers at once, so the run is logged here.
        # the audit line for that call has the arguments and the caller; this one has the run's time and outcome
        start = time.perf_counter()
        try:
            result = await self._target.run(arguments)
        except asyncio.CancelledError:
            self._ended(start, 'cancelled')
            raise
        except Exception as e:
            self._ended(start, 'error', type(e).__name__)
            raise
        # a backend's own error comes back as a result, not an exception
        self._ended(start, 'error' if result.is_error else 'ok')
        return result

    def _ended(self, start: float, outcome: str, error: str = '') -> None:
        ms = _ms(start)
        log.info('task tool=%s ms=%.0f result=%s%s', self.name, ms, outcome, f' type={error}' if error else '')
        audit.event('task', tool=self.name, ms=round(ms), result=outcome, error=error)


def _ms(start: float) -> float:
    return (time.perf_counter() - start) * 1000


def _execution():
    ''' the running task's execution, or None outside a task '''
    try:
        return current_execution.get()
    except LookupError:
        return None


def progress_relay():
    ''' a progress handler that shows a backend's progress messages as the running task's status, or None outside a task

    fastmcp's own relay runs in the backend client's receive loop, where the task's execution is out of reach, so a
    task's backend client gets this one, bound when the client is made inside the task
    '''
    execution = _execution()
    if execution is None:
        return None

    async def relay(progress: float, total: float | None, message: str | None) -> None:
        if not message:
            return
        try:
            await execution.progress.set_message(message)
        except Exception as e:
            log.debug('could not record task progress: %s', type(e).__name__)

    return relay
