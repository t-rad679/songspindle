"""The §4.4 capability and feature tables, and the exit-7 gate.

This module and `core/validate.py` are the only places in `core/` allowed to
look at a capability (enforced by tests/test_independence.py).
"""
from __future__ import annotations

from enum import Enum
from typing import Iterable

from tinkertune.errors import CapabilityUnsupported


class Capability(str, Enum):
    MULTI_PARENT = "multi_parent"
    INTERACTIVE_WIDGETS = "interactive_widgets"
    COLLECTION_VIEWS = "collection_views"


FEATURES: dict[str, frozenset[Capability]] = {
    "dashboard.widgets": frozenset({Capability.INTERACTIVE_WIDGETS}),
    "views.collections": frozenset({Capability.COLLECTION_VIEWS}),
    "pipeline.board": frozenset({Capability.COLLECTION_VIEWS}),
    "tree.clones": frozenset({Capability.MULTI_PARENT}),
}


def check(features: Iterable[str], capabilities: frozenset[Capability]) -> None:
    """Raise CapabilityUnsupported for the first feature whose requirement is missing."""
    for feature in features:
        for cap in sorted(FEATURES[feature], key=lambda c: c.value):
            if cap not in capabilities:
                raise CapabilityUnsupported(feature, cap.value)


def enabled(feature: str, capabilities: frozenset[Capability]) -> bool:
    return FEATURES[feature] <= capabilities
