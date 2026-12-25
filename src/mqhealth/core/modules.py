"""Module registry hook (empty in 0.2.0.dev0 / M0).

Later milestones (M1 queue depth, M2 channels, ...) register a ModuleSpec here. The Phase 1 queue
manager state flow is deliberately NOT a registered module: it is untouched.
"""


class ModuleSpec(object):
    """name: stable id; enabled(config) -> bool; run(context) -> ModuleOutput (defined by M1)."""

    def __init__(self, name, enabled, run):
        self.name = name
        self.enabled = enabled
        self.run = run


REGISTRY = []   # intentionally empty in M0
