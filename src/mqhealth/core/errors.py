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
