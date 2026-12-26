'''logging setup: rotating files under the logs dir

claudeplay.log is the gateway's operational log and tray.log the tray's; audit.log has a json line per request
(audit.py). none ever has results, tokens or query strings. each process writes its own files, because windows
won't rename a file that another process has open
'''

import logging
import os
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

LOG_NAME = 'claudeplay.log'
TRAY_LOG_NAME = 'tray.log'
AUDIT_NAME = 'audit.log'
_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'

# the audit log holds tool arguments, so it is larger and kept longer: 10 x 10 MB
AUDIT_BYTES = 10_000_000
AUDIT_KEEP = 10

# seconds before trying again to rotate a log that something else has open
ROTATE_RETRY = 60.0


class RotatingLog(RotatingFileHandler):
    ''' a rotating file that keeps growing while something else has it open, such as a second gateway or a log
    viewer; the standard handler drops every line from then on, because windows refuses the rename '''
    _retry_at = 0.0

    def shouldRollover(self, record) -> bool:  # noqa: N802
        return time.monotonic() >= self._retry_at and bool(super().shouldRollover(record))

    def doRollover(self) -> None:  # noqa: N802
        if self.stream:
            self.stream.close()
            self.stream = None
        try:
            # renaming the file to itself fails exactly when rotating it would, before any older log is moved
            os.replace(self.baseFilename, self.baseFilename)
        except OSError:
            self._retry_at = time.monotonic() + ROTATE_RETRY
            self.stream = self._open()
            return
        super().doRollover()


def setup(directory: Path | None = None, console: bool = False, tray: bool = False) -> Path:
    ''' attach a rotating file handler to the claudeplay and fastmcp loggers, and for a gateway the audit log's own file '''
    directory = directory or config.logs_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (TRAY_LOG_NAME if tray else LOG_NAME)

    handler = RotatingLog(path, maxBytes=1_000_000, backupCount=5, encoding='utf-8')
    handler.setFormatter(logging.Formatter(_FORMAT))
    handlers: list[logging.Handler] = [handler]
    if console:
        stream = logging.StreamHandler()
        stream.setFormatter(logging.Formatter(_FORMAT))
        handlers.append(stream)

    for name, level in (('claudeplay', logging.INFO), ('fastmcp', logging.WARNING)):
        logger = logging.getLogger(name)
        logger.setLevel(level)
        logger.handlers = list(handlers)
        logger.propagate = False

    # uvicorn's access log would record oauth callback query strings (codes, state); audit.HttpLog logs paths only
    logging.getLogger('uvicorn.access').disabled = True
    if tray:
        return path

    # each line is already a json object with its own timestamp
    audit = RotatingLog(directory / AUDIT_NAME, maxBytes=AUDIT_BYTES, backupCount=AUDIT_KEEP, encoding='utf-8')
    audit.setFormatter(logging.Formatter('%(message)s'))
    logger = logging.getLogger('claudeplay.audit')
    logger.setLevel(logging.INFO)
    logger.handlers = [audit]
    logger.propagate = False
    return path
