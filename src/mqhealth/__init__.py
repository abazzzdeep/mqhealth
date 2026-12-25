"""mqhealth - read-only IBM MQ production health monitoring."""

__version__ = "0.2.0.dev0"
SCHEMA_VERSION = 1

import logging as _logging

_logging.getLogger("mqhealth").addHandler(_logging.NullHandler())
