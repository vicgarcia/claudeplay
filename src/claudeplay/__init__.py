'''claudeplay: expose local stdio mcp servers as one claude.ai connector'''

__version__ = '1.0.0'


def run() -> None:
    from .cli import main
    main()


def run_tray() -> None:
    from .cli import main
    main(['tray'])
