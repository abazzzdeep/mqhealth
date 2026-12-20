"""Structured application logging (JSON lines by default).

Modules log with a short event name and put details in ``extra={"ctx": {...}}``.
"""

import json
import logging
import logging.handlers
import os
import sys

from mqhealth.core.errors import MqHealthError
from mqhealth.core.timeutil import iso_from_epoch

ROOT_LOGGER = "mqhealth"


class _RunIdFilter(logging.Filter):
    def __init__(self, run_id):
        logging.Filter.__init__(self)
        self.run_id = run_id

    def filter(self, record):
        record.run_id = self.run_id
        return True


class JsonFormatter(logging.Formatter):
    def format(self, record):
        d = {
            "ts": iso_from_epoch(record.created),
            "level": record.levelname,
            "logger": record.name,
            "event": record.getMessage(),
            "run_id": getattr(record, "run_id", None),
        }
        ctx = getattr(record, "ctx", None)
        if ctx:
            d["ctx"] = ctx
        if record.exc_info:
            d["exc"] = self.formatException(record.exc_info)
        return json.dumps(d, default=str, sort_keys=False)


class TextFormatter(logging.Formatter):
    def format(self, record):
        base = "%s %-7s %s %s" % (iso_from_epoch(record.created), record.levelname,
                                  record.name, record.getMessage())
        ctx = getattr(record, "ctx", None)
        if ctx:
            base += " " + " ".join("%s=%s" % (k, v) for k, v in sorted(ctx.items()))
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def configure_logging(log_cfg, run_id, level_override=None):
    """(Re)configure the 'mqhealth' logger. Idempotent."""
    logger = logging.getLogger(ROOT_LOGGER)
    for h in list(logger.handlers):
        logger.removeHandler(h)
        try:
            h.close()
        except Exception:  # noqa: BLE001
            pass
    logger.setLevel(getattr(logging, (level_override or log_cfg.level).upper()))
    logger.propagate = False
    formatter = JsonFormatter() if log_cfg.format == "json" else TextFormatter()
    flt = _RunIdFilter(run_id)

    handlers = []
    if log_cfg.console:
        handlers.append(logging.StreamHandler(sys.stderr))
    if log_cfg.file:
        try:
            directory = os.path.dirname(log_cfg.file)
            if directory:
                os.makedirs(directory, mode=0o750, exist_ok=True)
            handlers.append(logging.handlers.RotatingFileHandler(
                log_cfg.file, maxBytes=log_cfg.max_bytes, backupCount=log_cfg.backup_count,
                encoding="utf-8"))
        except OSError as exc:
            raise MqHealthError("log file is not writable (%s): %s" % (log_cfg.file, exc))
    if not handlers:
        handlers.append(logging.NullHandler())
    for h in handlers:
        h.setFormatter(formatter)
        h.addFilter(flt)
        logger.addHandler(h)
    return logger
