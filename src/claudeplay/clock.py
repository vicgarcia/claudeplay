'''get_current_timestamp: the date and time on this machine, in its own time zone

every server that deals with dates needs "now", so the gateway always has a clock rather than relying on one
backend happening to offer it
'''

from datetime import datetime
from typing import Any

from fastmcp.tools import Tool
from mcp.types import ToolAnnotations

TOOL_NAME = 'get_current_timestamp'

DESCRIPTION = '''The current date and time on the user's laptop. Use it instead of relying on your own sense of the date.

Returns a dictionary with the date (YYYY-MM-DD), the time (12-hour with AM or PM), the day of the week, the time zone and its offset from UTC, and the full ISO 8601 timestamp.'''


def format_timestamp(now: datetime) -> dict[str, Any]:
    ''' an aware local datetime in the forms the tool returns '''
    minutes = int(now.utcoffset().total_seconds() // 60)
    sign = '+' if minutes >= 0 else '-'
    return {
        'date': now.strftime('%Y-%m-%d'),
        # built by hand: %p follows the system locale, which may not say AM/PM
        'time': f"{now.hour % 12 or 12}:{now.minute:02d} {'AM' if now.hour < 12 else 'PM'}",
        'day_of_week': now.strftime('%A'),
        'timezone': now.tzname() or '',
        'utc_offset': f'{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}',
        'iso': now.isoformat(timespec='seconds'),
    }


def get_current_timestamp() -> dict[str, Any]:
    return format_timestamp(datetime.now().astimezone())


def tool() -> Tool:
    return Tool.from_function(
        get_current_timestamp,
        name=TOOL_NAME,
        title='Get the current time',
        description=DESCRIPTION,
        annotations=ToolAnnotations(title='Get the current time', read_only_hint=True, open_world_hint=False),
    )
