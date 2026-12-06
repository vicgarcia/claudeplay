'''a stdio backend with a tool that takes a while and reports its progress, for background task tests'''

import os
import time

from stdio_mcp import serve

STEP = 0.4


def wait(steps: int, progress) -> str:
    ''' take steps, reporting each one '''
    # FAKE_CALLS names a file that gets a line per call, so a test can tell a run that started twice
    calls = os.environ.get('FAKE_CALLS')
    if calls:
        with open(calls, 'a') as f:
            f.write('wait\n')
    for i in range(steps):
        progress(i + 1, f'step {i + 1} of {steps}')
        time.sleep(STEP)
    return f'waited {steps} steps'


def fail(steps: int) -> str:
    ''' fail as a backend error '''
    raise RuntimeError('it went wrong')


def ping() -> str:
    return 'pong'


if __name__ == '__main__':
    serve('slow', [wait, fail, ping])
