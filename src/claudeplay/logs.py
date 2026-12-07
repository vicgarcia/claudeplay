'''logging setup: rotating files under the logs dir

claudeplay.log is the operational log; audit.log has a json line per request (audit.py). neither ever has results,
tokens or query strings
'''

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path

from . import config

LOG_NAME = 'claudeplay.log'
AUDIT_NAME = 'audit.log'
_FORMAT = '%(asctime)s %(levelname)s %(name)s: %(message)s'

# the audit log holds tool arguments, so it is larger and kept longer: 10 x 10 MB
AUDIT_BYTES = 10_000_000
AUDIT_KEEP = 10


def setup(directory: Path | None = None, console: bool = False) -> Path:
    ''' attach a rotating file handler to the claudeplay and fastmcp loggers, and the audit log's own file '''
    directory = directory or config.logs_dir()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / LOG_NAME

    handler = RotatingFileHandler(path, maxBytes=1_000_000, backupCount=5, encoding='utf-8')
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

    # each line is already a json object with its own timestamp
    audit = RotatingFileHandler(directory / AUDIT_NAME, maxBytes=AUDIT_BYTES, backupCount=AUDIT_KEEP, encoding='utf-8')
    audit.setFormatter(logging.Formatter('%(message)s'))
    logger = logging.getLogger('claudeplay.audit')
    logger.setLevel(logging.INFO)
    logger.handlers = [audit]
    logger.propagate = False

    # uvicorn's access log would record oauth callback query strings (codes, state); audit.HttpLog logs paths only
    logging.getLogger('uvicorn.access').disabled = True
    return path
