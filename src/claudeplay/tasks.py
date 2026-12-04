'''background tasks: a tool marked task: true in toolkit.yaml answers claude with a task and runs in the gateway

claude.ai gives a connector's tool call about four minutes. a task-capable client (one that sends the tasks extension,
io.modelcontextprotocol/tasks, on the 2026-07-28 protocol) instead gets a task id at once, then polls for the status
and the result. the gateway runs the call in fastmcp-tasks' in-memory worker and waits on the backend over stdio
however long it takes, so the backend needs no task support of its own. other clients get an ordinary call.

fastmcp's proxies refuse tasks, so each task tool is a Background tool of the gateway's own that forwards to the
presented proxied tool. it has to exist when the gateway starts, because the worker registers task tools then,
before any backend has listed its tools; it takes the backend tool's schema and text once the toolkit presents it.
'''

import logging
from datetime import timedelta
from typing import Any

from docket.dependencies import current_execution
from fastmcp.exceptions import ToolError
from fastmcp.tools import Tool
from fastmcp.tools.base import ToolResult
from fastmcp.utilities.tasks import TaskConfig
from fastmcp_tasks import TasksExtension
from pydantic import PrivateAttr

log = logging.getLogger('claudeplay.tasks')

# how long a task and its result are kept, from when it starts; claude asks for a finished result to be kept an
# hour, and a result left unread costs only memory
KEEP = timedelta(hours=24)

# how often claude is told to ask for the status
POLL = timedelta(seconds=5)


def extension() -> TasksExtension:
    ''' the tasks extension, in memory: the gateway is one process, so it needs no redis '''
    return TasksExtension(url='memory://', execution_ttl=KEEP)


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
        return await self._target.run(arguments)


def progress_relay():
    ''' a progress handler that shows a backend's progress messages as the running task's status, or None outside a task

    fastmcp's own relay runs in the backend client's receive loop, where the task's execution is out of reach, so a
    task's backend client gets this one, bound when the client is made inside the task
    '''
    try:
        execution = current_execution.get()
    except LookupError:
        return None

    async def relay(progress: float, total: float | None, message: str | None) -> None:
        if not message:
            return
        try:
            await execution.progress.set_message(message)
        except Exception as e:
            log.debug('could not record task progress: %s', type(e).__name__)

    return relay
