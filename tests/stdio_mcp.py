'''just enough of an mcp stdio server for the fake backends, on the standard library alone

the fakes used to be fastmcp servers, which spend over two seconds importing and starting; this starts in a
tenth of that, and the gateway still talks to a real subprocess over stdio. it answers initialize, ping,
tools/list and tools/call, and sends progress for a tool that reports it; anything else is method not found
'''

import inspect
import json
import os
import sys
import time
import types
from typing import Callable

SCHEMAS = {str: {'type': 'string'}, int: {'type': 'integer'}}


def _schema(fn: Callable) -> dict:
    ''' the input schema of a function whose arguments are str or int, optionally | None

    an argument named progress is not part of it: it is given a function that reports progress to the caller
    '''
    properties, required = {}, []
    for p in inspect.signature(fn).parameters.values():
        if p.name == 'progress':
            continue
        kinds = [a for a in getattr(p.annotation, '__args__', (p.annotation,)) if a is not types.NoneType]
        schema = SCHEMAS[kinds[0]]
        if p.default is inspect.Parameter.empty:
            required.append(p.name)
        else:
            schema = {'anyOf': [schema, {'type': 'null'}], 'default': p.default}
        properties[p.name] = schema
    return {'type': 'object', 'properties': properties, 'required': required}


def _describe(fn: Callable) -> dict:
    tool = {'name': fn.__name__, 'inputSchema': _schema(fn)}
    if fn.__doc__:
        tool['description'] = inspect.cleandoc(fn.__doc__)
    return tool


def _send(message: dict) -> None:
    sys.stdout.buffer.write(json.dumps(message).encode() + b'\n')
    sys.stdout.buffer.flush()


def _progress(params: dict) -> Callable[[int, str], None]:
    ''' reports progress the way the mcp sdk does: only when the caller asked for it with a progress token '''
    token = (params.get('_meta') or {}).get('progressToken')

    def report(done: int, message: str) -> None:
        if token is not None:
            _send({'jsonrpc': '2.0', 'method': 'notifications/progress',
                   'params': {'progressToken': token, 'progress': done, 'message': message}})
    return report


def _call(tools: dict[str, Callable], params: dict) -> dict:
    fn = tools[params['name']]
    arguments = dict(params.get('arguments') or {})
    if 'progress' in inspect.signature(fn).parameters:
        arguments['progress'] = _progress(params)
    try:
        result = fn(**arguments)
    except Exception as e:
        return {'content': [{'type': 'text', 'text': f'{type(e).__name__}: {e}'}], 'isError': True}
    if isinstance(result, str):
        return {'content': [{'type': 'text', 'text': result}], 'isError': False}
    reply = {'content': [{'type': 'text', 'text': json.dumps(result)}], 'isError': False}
    if isinstance(result, dict):
        reply['structuredContent'] = result
    return reply


def serve(name: str, tools: list[Callable], instructions: str | None = None) -> None:
    ''' answer json-rpc on stdin until it closes; FAKE_STARTUP_DELAY stands in for a slow start, like uvx resolving its environment '''
    time.sleep(float(os.environ.get('FAKE_STARTUP_DELAY', '0')))
    by_name = {fn.__name__: fn for fn in tools}
    for line in sys.stdin.buffer:
        message = json.loads(line)
        if 'id' not in message:
            continue  # a notification
        method, params = message.get('method'), message.get('params') or {}
        reply = {'jsonrpc': '2.0', 'id': message['id']}
        if method == 'initialize':
            reply['result'] = {
                'protocolVersion': params.get('protocolVersion'),
                'capabilities': {'tools': {}},
                'serverInfo': {'name': name, 'version': '0'},
            } | ({'instructions': instructions} if instructions else {})
        elif method == 'ping':
            reply['result'] = {}
        elif method == 'tools/list':
            reply['result'] = {'tools': [_describe(fn) for fn in tools]}
        elif method == 'tools/call' and params.get('name') in by_name:
            reply['result'] = _call(by_name, params)
        else:
            reply['error'] = {'code': -32601, 'message': 'Method not found'}
        _send(reply)
