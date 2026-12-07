'''the audit log: one json line per http request and per mcp message, saying who sent it and from where

every request reaches the gateway from cloudflared on localhost, so the caller's address is cloudflare's
cf-connecting-ip header, trusted only when the connection itself is from loopback. claude.ai's own calls come from
anthropic's servers, so a request from anywhere else, or one that gets a 401, is the thing to look for.

mcp messages are logged with their parameters, tool arguments included, with values under secret-looking keys
redacted and long strings cut short. results never are, and neither are http bodies or query strings: the oauth
endpoints carry codes, client secrets and tokens in them.
'''

import json
import logging
import re
import time
from datetime import UTC, datetime
from typing import Any

from fastmcp.server.dependencies import get_access_token, get_http_request
from fastmcp.server.middleware import Middleware, MiddlewareContext

log = logging.getLogger('claudeplay.audit')
ops = logging.getLogger('claudeplay.gateway')

# a string argument longer than this is cut, so a whole file written through a tool doesn't fill the log
ARG_LIMIT = 4096
UA_LIMIT = 200

LOOPBACK = {'127.0.0.1', '::1', 'localhost'}

# keys whose values are redacted wherever they appear in a message's parameters
SECRET_KEY = re.compile(r'(^|[_-])(token|secret|password|passwd|api[_-]?key|authorization|cookie|credentials?)$', re.IGNORECASE)


def event(kind: str, **fields: Any) -> None:
    ''' write one audit line; empty fields are left out '''
    record = {'ts': datetime.now(UTC).isoformat(timespec='milliseconds'), 'event': kind}
    record.update({k: v for k, v in fields.items() if v not in (None, '', {}, [])})
    log.info(json.dumps(record, default=str, ensure_ascii=False))


def scrub(value: Any, key: str = '') -> Any:
    ''' a copy of value safe to log: secret-looking keys redacted, long strings cut '''
    if key and SECRET_KEY.search(key):
        return '[redacted]'
    if isinstance(value, str):
        return value if len(value) <= ARG_LIMIT else f'{value[:ARG_LIMIT]}...[+{len(value) - ARG_LIMIT} chars]'
    if isinstance(value, dict):
        return {k: scrub(v, str(k)) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [scrub(v) for v in value]
    return value


def origin(headers: dict[str, str], peer: str) -> dict[str, str]:
    ''' where a request came from: the caller's address and what cloudflare says about it '''
    forwarded = peer in LOOPBACK and bool(headers.get('cf-connecting-ip'))
    return {
        'ip': headers['cf-connecting-ip'] if forwarded else peer,
        'via': 'tunnel' if forwarded else 'direct',
        'country': headers.get('cf-ipcountry', ''),
        'ray': headers.get('cf-ray', ''),
        'host': headers.get('host', ''),
        'ua': headers.get('user-agent', '')[:UA_LIMIT],
    }


def user_of(token: Any) -> dict[str, str]:
    ''' the github id and login an access token belongs to '''
    if token is None:
        return {}
    claims = getattr(token, 'claims', None) or {}
    return {'user': str(token.subject or ''), 'login': str(claims.get('login') or '')}


def current() -> dict[str, str]:
    ''' origin, user and session of the http request being handled, or nothing outside one '''
    try:
        request = get_http_request()
    except RuntimeError:
        return {}
    headers = {k.lower(): v for k, v in request.headers.items()}
    fields = origin(headers, request.client.host if request.client else '')
    fields['session'] = headers.get('mcp-session-id', '')
    fields.update(user_of(get_access_token()))
    return fields


class HttpLog:
    ''' asgi middleware, outermost, so requests the host check or sign-in turn away are logged too '''

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            return await self.app(scope, receive, send)
        start = time.perf_counter()
        status = 0

        async def sending(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
            await send(message)

        try:
            await self.app(scope, receive, sending)
        finally:
            headers = {k.decode('latin-1').lower(): v.decode('latin-1') for k, v in scope.get('headers', [])}
            client = scope.get('client')
            # the path only: query strings carry oauth codes and state
            event(
                'http',
                method=scope.get('method', ''),
                path=scope.get('path', ''),
                status=status,
                ms=round((time.perf_counter() - start) * 1000),
                **origin(headers, client[0] if client else ''),
                session=headers.get('mcp-session-id', ''),
                **user_of(getattr(scope.get('user'), 'access_token', None)),
            )


def _params(context: MiddlewareContext) -> Any:
    message = context.message
    if hasattr(message, 'model_dump'):
        message = message.model_dump(mode='json', by_alias=True, exclude_none=True)
    if not isinstance(message, dict):
        return None
    # initialize arrives as the whole request rather than its params
    if 'method' in message and 'params' in message:
        message = message['params'] or {}
    return scrub(message)


class McpLog(Middleware):
    ''' every mcp message with its parameters, caller and outcome, never its result

    tool calls also get a one-line entry in the gateway log, as before: name, time and outcome
    '''

    async def on_message(self, context: MiddlewareContext, call_next):
        start = time.perf_counter()
        fields: dict[str, Any] = {'method': context.method, 'type': context.type}
        params = _params(context)
        if context.method == 'tools/call' and params is not None:
            fields['tool'] = params.pop('name', '')
            fields['arguments'] = params.pop('arguments', {})
        if params is not None:
            # the newer protocol repeats the client's details in every message's _meta; keep only who it is
            meta = params.pop('_meta', None) or {}
            info = params.get('clientInfo') or meta.get('io.modelcontextprotocol/clientInfo') or {}
            fields['client'] = ' '.join(str(info[k]) for k in ('name', 'version') if info.get(k))
        if params:
            fields['params'] = params
        fields.update(current())
        try:
            result = await call_next(context)
        except Exception as e:
            ms = round((time.perf_counter() - start) * 1000)
            event('mcp', **fields, ms=ms, result='error', error=type(e).__name__)
            if context.method == 'tools/call':
                ops.info('tool=%s ms=%d result=error type=%s', fields.get('tool'), ms, type(e).__name__)
            raise
        ms = round((time.perf_counter() - start) * 1000)
        # a backend's own error is a result, not an exception
        outcome = 'error' if getattr(result, 'isError', False) or getattr(result, 'is_error', False) else 'ok'
        event('mcp', **fields, ms=ms, result=outcome)
        if context.method == 'tools/call':
            ops.info('tool=%s ms=%d result=%s', fields.get('tool'), ms, outcome)
        return result
