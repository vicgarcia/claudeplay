'''a tiny stdio mcp server used as a backend in tests'''

from stdio_mcp import serve


def echo(text: str) -> str:
    ''' return the text unchanged '''
    return text


def ping() -> str:
    return 'pong'


if __name__ == '__main__':
    serve('fake', [echo, ping])
