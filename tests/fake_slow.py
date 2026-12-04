'''a stdio backend with a tool that takes a while and reports its progress, for background task tests'''

import time

from stdio_mcp import serve

STEP = 0.4


def wait(steps: int, progress) -> str:
    ''' take steps, reporting each one '''
    for i in range(steps):
        progress(i + 1, f'step {i + 1} of {steps}')
        time.sleep(STEP)
    return f'waited {steps} steps'


def ping() -> str:
    return 'pong'


if __name__ == '__main__':
    serve('slow', [wait, ping])
