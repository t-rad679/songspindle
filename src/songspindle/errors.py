"""Every failure the command can report, one class per §10 exit code.

The command never prompts: a decision is an exit code plus the choices,
rendered one per line so a skill can relay them to the owner.
"""
from __future__ import annotations


class SongSpindleError(Exception):
    exit_code = 1

    def __init__(self, message: str, choices: tuple[str, ...] | list[str] = ()):
        self.message = message
        self.choices = tuple(choices)
        super().__init__(message)

    def __str__(self) -> str:
        if not self.choices:
            return self.message
        return self.message + "".join(f"\n  - {c}" for c in self.choices)


class UsageError(SongSpindleError):
    exit_code = 2


class NoLibraryError(SongSpindleError):
    exit_code = 3


class ValidationFindings(SongSpindleError):
    exit_code = 4


class LockedError(SongSpindleError):
    exit_code = 5


class BackendUnreachable(SongSpindleError):
    exit_code = 6


class CapabilityUnsupported(SongSpindleError):
    """The §4.4 stop-and-ask case: the message names the feature and the capability."""
    exit_code = 7

    def __init__(self, feature: str, capability: str):
        self.feature = feature
        self.capability = capability
        super().__init__(
            f"feature {feature!r} needs capability {capability!r}, which the active backend lacks; "
            f"set up Trilium or an Obsidian vault that supports it",
            choices=("set up Trilium", "set up an Obsidian vault"),
        )


class RefusedError(SongSpindleError):
    exit_code = 8


class ProviderError(SongSpindleError):
    exit_code = 9


class UnsettledApplyError(SongSpindleError):
    """Cycle 2 §6.3 outcome 2: Mixxx was mutated (or cannot be proven unmutated) by
    `crates apply` and the run did not finish settling the backend. Hard Rule 5 keys on
    this exit code: do not re-run without the owner."""
    exit_code = 10
