"""Exception types. Each carries the process exit code the CLI should use."""


class MqHealthError(Exception):
    exit_code = 70  # internal / unexpected


class ConfigError(MqHealthError):
    exit_code = 64  # usage / configuration

    def __init__(self, problems):
        if isinstance(problems, str):
            problems = [problems]
        self.problems = list(problems)
        MqHealthError.__init__(self, "; ".join(self.problems))


class CommandNotAllowed(MqHealthError):
    """A command was requested that the read-only allowlist does not permit.

    This always indicates a programming or configuration error, never a
    runtime condition of the MQ host.
    """


class SnapshotWriteError(MqHealthError):
    pass


class LockHeld(MqHealthError):
    """Another mqhealth run holds the state-directory lock; this run does nothing."""
    exit_code = 75  # EX_TEMPFAIL


class StateError(MqHealthError):
    """The state directory is unsafe or unusable (configuration/deployment problem)."""


class PathNotAllowed(MqHealthError):
    """A file path outside the permitted read roots was requested (programming/config error)."""
