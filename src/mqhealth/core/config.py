"""JSON configuration loading and strict validation (standard library only).

Design rules:
  * Unknown keys are rejected (a typo must not silently disable a check).
  * Keys beginning with "_" are ignored so JSON files can carry comments.
  * Paths must be absolute: cron/systemd working directories are unpredictable.
  * No MQ paths, queue manager names, hosts or thresholds are defaulted here.
    The only built-in defaults are operational safety nets (command timeout,
    output cap) and logging settings.
"""

import copy
import json
import os
import re
from types import SimpleNamespace

from mqhealth.core.errors import ConfigError
from mqhealth.core.models import Status

CONFIG_ENV_VAR = "MQHEALTH_CONFIG"

DEFAULT_ENV_PASSTHROUGH = ["PATH", "HOME", "USER", "LOGNAME", "TMPDIR", "LD_LIBRARY_PATH"]
EXPECTED_STATES = ("running", "stopped", "any")
LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR")
LOG_FORMATS = ("json", "text")


class _F(object):
    def __init__(self, kind, default):
        self.kind = kind
        self.default = default


_SPEC = {
    "schema_version": _F("int_pos", 1),
    "mq": {
        # Optional hints for locating the first MQ utility. Each entry may be an
        # installation path (".../bin" is appended) or a bin directory.
        "bootstrap_paths": _F("abs_path_list", []),
        "use_env_installation_path": _F("bool", True),   # honour MQ_INSTALLATION_PATH
        "use_path_lookup": _F("bool", True),             # search $PATH
        "env_passthrough": _F("list_str", list(DEFAULT_ENV_PASSTHROUGH)),
        "extra_env": _F("dict_str_str", {}),
        "admin_group": _F("str", "mqm"),                 # only used to report membership
    },
    "discovery": {
        "queue_managers": {
            "include": _F("list_str", ["*"]),
            "exclude": _F("list_str", []),
        },
    },
    "queue_managers": {
        "overrides": _F("qm_overrides", {}),
    },
    "checks": {
        "qmgr_state": {
            "enabled": _F("bool", True),
            "severity": _F("severity_map", {}),
        },
    },
    "runner": {
        "default_timeout_s": _F("number_pos", 30),
        "timeouts_s": _F("timeout_map", {}),
        "max_output_bytes": _F("int_pos", 1048576),
        "max_output_bytes_by_tool": _F("bytes_map", {}),
    },
    "state": {
        "dir": _F("abs_path_or_null", None),             # application-owned state directory
        "forbidden_roots": _F("abs_path_list", []),      # extra locations that must never hold state
    },
    "files": {
        "extra_roots": _F("abs_path_list", []),          # additional read-only roots (DataPath is added at runtime)
        "read_timeout_s": _F("number_pos", 10),
        "max_read_bytes": _F("int_pos", 1048576),
    },
    "output": {
        "snapshot_dir": _F("abs_path_or_null", None),
        "file_mode": _F("mode_octal", "0600"),
    },
    "logging": {
        "level": _F("log_level", "INFO"),
        "format": _F("log_format", "json"),
        "console": _F("bool", True),
        "file": _F("abs_path_or_null", None),
        "max_bytes": _F("int_pos", 10485760),
        "backup_count": _F("int_nonneg", 5),
    },
    "audit": {
        "file": _F("abs_path_or_null", None),
        "store_output": _F("bool", False),
    },
}

_QM_NAME_RE = re.compile(r"^[A-Za-z0-9._%/*?]{1,48}$")


def _normalise_state(text):
    return " ".join(text.lower().split())


def _check(kind, v):
    """Return (error_message_or_None, normalised_value)."""
    if kind == "bool":
        return (None, v) if isinstance(v, bool) else ("must be true or false", v)
    if kind == "str":
        return (None, v) if isinstance(v, str) and v else ("must be a non-empty string", v)
    if kind == "int_pos":
        ok = isinstance(v, int) and not isinstance(v, bool) and v > 0
        return (None, v) if ok else ("must be a positive integer", v)
    if kind == "int_nonneg":
        ok = isinstance(v, int) and not isinstance(v, bool) and v >= 0
        return (None, v) if ok else ("must be an integer >= 0", v)
    if kind == "number_pos":
        ok = isinstance(v, (int, float)) and not isinstance(v, bool) and v > 0
        return (None, v) if ok else ("must be a positive number", v)
    if kind == "list_str":
        ok = isinstance(v, list) and all(isinstance(x, str) and x for x in v)
        return (None, v) if ok else ("must be a list of non-empty strings", v)
    if kind == "dict_str_str":
        ok = isinstance(v, dict) and all(isinstance(k, str) and isinstance(x, str) for k, x in v.items())
        return (None, v) if ok else ("must be an object of string values", v)
    if kind == "abs_path_or_null":
        if v is None:
            return None, None
        p = os.path.expanduser(v) if isinstance(v, str) else None
        if p and os.path.isabs(p):
            return None, p
        return "must be an absolute path or null", v
    if kind == "abs_path_list":
        if not isinstance(v, list):
            return "must be a list of absolute paths", v
        out = []
        for x in v:
            p = os.path.expanduser(x) if isinstance(x, str) else None
            if not p or not os.path.isabs(p):
                return "every entry must be an absolute path (got %r)" % (x,), v
            out.append(p)
        return None, out
    if kind == "log_level":
        ok = isinstance(v, str) and v.upper() in LOG_LEVELS
        return (None, v.upper()) if ok else ("must be one of %s" % ", ".join(LOG_LEVELS), v)
    if kind == "log_format":
        ok = isinstance(v, str) and v.lower() in LOG_FORMATS
        return (None, v.lower()) if ok else ("must be one of %s" % ", ".join(LOG_FORMATS), v)
    if kind == "mode_octal":
        if isinstance(v, str) and re.match(r"^0?[0-7]{3,4}$", v):
            return None, int(v, 8)
        return 'must be an octal string such as "0600"', v
    if kind == "timeout_map":
        ok = isinstance(v, dict) and all(
            isinstance(k, str) and isinstance(x, (int, float)) and not isinstance(x, bool) and x > 0
            for k, x in v.items())
        return (None, v) if ok else ("must map tool names to positive numbers", v)
    if kind == "bytes_map":
        ok = isinstance(v, dict) and all(
            isinstance(k, str) and isinstance(x, int) and not isinstance(x, bool) and x > 0
            for k, x in v.items())
        return (None, v) if ok else ("must map tool names to positive integers (bytes)", v)
    if kind == "severity_map":
        if not isinstance(v, dict):
            return "must map queue manager states to statuses", v
        valid = [s.value for s in Status]
        out = {}
        for k, x in v.items():
            if not isinstance(x, str) or x.upper() not in valid:
                return "status for %r must be one of %s" % (k, ", ".join(valid)), v
            out[_normalise_state(k)] = x.upper()
        return None, out
    if kind == "qm_overrides":
        if not isinstance(v, dict):
            return "must map queue manager names to settings", v
        for name, body in v.items():
            if not _QM_NAME_RE.match(name):
                return "invalid queue manager name/pattern %r" % (name,), v
            if not isinstance(body, dict):
                return "override for %r must be an object" % (name,), v
            for k in body:
                if k.startswith("_"):
                    continue
                if k != "expected_state":
                    return "override for %r has unknown key %r" % (name, k), v
            es = body.get("expected_state")
            if es is not None and es not in EXPECTED_STATES:
                return "expected_state for %r must be one of %s" % (name, ", ".join(EXPECTED_STATES)), v
        return None, v
    raise AssertionError("unknown spec kind " + kind)


def _apply(spec, raw, path, problems):
    result = {}
    if raw is None:
        raw = {}
    if not isinstance(raw, dict):
        problems.append("%s: must be an object" % (path or "config"))
        raw = {}
    for key in raw:
        if key.startswith("_"):
            continue
        if key not in spec:
            problems.append("%s: unknown key" % ((path + "." if path else "") + key))
    for key, fld in spec.items():
        p = (path + "." if path else "") + key
        if isinstance(fld, dict):
            result[key] = _apply(fld, raw.get(key), p, problems)
            continue
        if key in raw:
            err, value = _check(fld.kind, raw[key])
            if err:
                problems.append("%s: %s" % (p, err))
                value = copy.deepcopy(fld.default)
        else:
            err, value = _check(fld.kind, copy.deepcopy(fld.default))
            if err:  # defaults are trusted; this guards against spec mistakes
                raise AssertionError("bad default for " + p)
        result[key] = value
    return result


def _to_ns(obj, spec):
    """Turn spec sections into namespaces; leaf values (even dicts) stay as-is."""
    out = {}
    for key, fld in spec.items():
        out[key] = _to_ns(obj[key], fld) if isinstance(fld, dict) else obj[key]
    return SimpleNamespace(**out)


class Config(object):
    """Validated, attribute-style configuration."""

    def __init__(self, data, source_path=None):
        self._data = data
        self.source_path = source_path
        self.mq = _to_ns(data["mq"], _SPEC["mq"])
        self.discovery = _to_ns(data["discovery"], _SPEC["discovery"])
        self.checks = _to_ns(data["checks"], _SPEC["checks"])
        self.runner = _to_ns(data["runner"], _SPEC["runner"])
        self.output = _to_ns(data["output"], _SPEC["output"])
        self.logging = _to_ns(data["logging"], _SPEC["logging"])
        self.audit = _to_ns(data["audit"], _SPEC["audit"])
        self.state = _to_ns(data["state"], _SPEC["state"])
        self.files = _to_ns(data["files"], _SPEC["files"])
        # Plain dicts keep arbitrary keys (queue manager names) intact.
        self.qm_overrides = data["queue_managers"]["overrides"]
        self.qmgr_state_severity = data["checks"]["qmgr_state"]["severity"]
        self.timeouts_s = data["runner"]["timeouts_s"]
        self.max_output_bytes_by_tool = data["runner"]["max_output_bytes_by_tool"]

    def expected_state_for(self, qm_name):
        """Exact name match wins; otherwise the first matching wildcard pattern."""
        import fnmatch
        body = self.qm_overrides.get(qm_name)
        if body and body.get("expected_state"):
            return body["expected_state"]
        for pattern, body in self.qm_overrides.items():
            if pattern != qm_name and fnmatch.fnmatchcase(qm_name, pattern) and body.get("expected_state"):
                return body["expected_state"]
        return "running"

    def to_dict(self):
        return copy.deepcopy(self._data)


def load_config(path=None, environ=None):
    environ = os.environ if environ is None else environ
    path = path or environ.get(CONFIG_ENV_VAR)
    raw = {}
    if path:
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except FileNotFoundError:
            raise ConfigError("configuration file not found: %s" % path)
        except PermissionError:
            raise ConfigError("configuration file not readable: %s" % path)
        except ValueError as exc:
            raise ConfigError("configuration file is not valid JSON (%s): %s" % (path, exc))
    problems = []
    data = _apply(_SPEC, raw, "", problems)
    if problems:
        raise ConfigError(problems)
    return Config(data, source_path=path)
