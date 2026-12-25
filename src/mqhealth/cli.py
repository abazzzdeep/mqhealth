"""Command line entry point.

    mqhealth [--config FILE] [--log-level L] <command>
    commands: validate-config | discover | preflight | collect

Exit codes
    collect:    0 all OK/INFO, 1 WARNING, 2 CRITICAL, 3 UNKNOWN (no CRITICAL)
    preflight:  0 ready, 1 limited, 3 nothing usable
    discover:   0 ok, 3 problems or nothing found
    any:        64 configuration/usage error, 70 internal error,
                75 another run holds the state-directory lock (nothing was collected)
"""

import argparse
import json
import sys

from mqhealth import __version__
from mqhealth.app import build_runner, discovery_exit_code, new_run_id, run_collect
from mqhealth.core.config import load_config
from mqhealth.core.errors import ConfigError, MqHealthError
from mqhealth.core.logging_setup import configure_logging
from mqhealth.discovery.environment import discover_environment
from mqhealth.preflight.preflight import run_preflight
from mqhealth.report.console import format_collect_summary, format_preflight
from mqhealth.snapshot.writer import write_snapshot


def build_parser():
    p = argparse.ArgumentParser(prog="mqhealth", description="Read-only IBM MQ health collector")
    p.add_argument("--version", action="version", version="mqhealth " + __version__)
    p.add_argument("--config", help="path to JSON configuration (or set MQHEALTH_CONFIG)")
    p.add_argument("--log-level", choices=["DEBUG", "INFO", "WARNING", "ERROR"], help="override logging.level")
    sub = p.add_subparsers(dest="command")
    sub.required = True

    v = sub.add_parser("validate-config", help="validate the configuration and exit")
    v.add_argument("--show", action="store_true", help="print the effective configuration")

    sub.add_parser("discover", help="list installations and queue managers as JSON")

    pf = sub.add_parser("preflight", help="report which checks are available on this host")
    pf.add_argument("--probe-mqsc", action="store_true",
                    help="also send one 'DISPLAY QMSTATUS' per running queue manager to test MQSC access")
    pf.add_argument("--format", choices=["text", "json"], default="text")

    c = sub.add_parser("collect", help="collect health data and write a JSON snapshot")
    c.add_argument("--output-dir", help="override output.snapshot_dir")
    c.add_argument("--stdout", action="store_true", help="print the snapshot JSON instead of writing a file")
    return p


def main(argv=None, environ=None):
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config, environ)
    except ConfigError as exc:
        for problem in exc.problems:
            print("config error: %s" % problem, file=sys.stderr)
        return exc.exit_code

    if args.command == "validate-config":
        print("configuration OK" + (" (%s)" % config.source_path if config.source_path else " (built-in defaults)"))
        if args.show:
            print(json.dumps(config.to_dict(), indent=2))
        return 0

    run_id = new_run_id()
    try:
        configure_logging(config.logging, run_id, args.log_level)
        runner, allowlist, audit = build_runner(config, run_id, environ)

        if args.command == "discover":
            env = discover_environment(runner, config, allowlist)
            print(json.dumps({
                "installations": [i.to_dict() for i in env.installations],
                "queue_managers": [{"name": q.name, "listed_status": q.listed_status,
                                    "installation_name": q.inst_name, "installation_path": q.inst_path,
                                    "installation_version": q.inst_version} for q in env.queue_managers],
                "excluded": env.excluded,
                "issues": [f.to_dict() for f in env.findings]}, indent=2))
            return discovery_exit_code(env)

        if args.command == "preflight":
            report = run_preflight(config, runner, allowlist, probe_mqsc=args.probe_mqsc)
            print(json.dumps(report, indent=2) if args.format == "json" else format_preflight(report))
            return {"ready": 0, "limited": 1}.get(report["result"], 3)

        if args.command == "collect":
            out_dir = args.output_dir or config.output.snapshot_dir
            if not args.stdout and not out_dir:
                print("config error: set output.snapshot_dir, pass --output-dir, or use --stdout",
                      file=sys.stderr)
                return 64
            snapshot, code = run_collect(config, runner, allowlist, audit, run_id)
            if args.stdout:
                print(json.dumps(snapshot, indent=2))
            else:
                path = write_snapshot(snapshot, out_dir, config.output.file_mode)
                print(format_collect_summary(snapshot, path))
            return code
    except MqHealthError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return exc.exit_code
    except Exception as exc:  # noqa: BLE001 - last-resort guard; log then fail loudly
        import logging
        logging.getLogger("mqhealth").exception("unhandled_error")
        print("internal error: %s: %s" % (type(exc).__name__, exc), file=sys.stderr)
        return 70
    return 70
