"""
DEPRECATED — Citation requirements removed per VES-67.

Citation rules are now embedded directly in agent-specific prompts
(e.g., Scout synthesizer) rather than as a shared atom.

This file is kept for backward compatibility with any stale imports.
"""

import warnings as _warnings

_warnings.warn(
    "CITATION_REQUIRED is deprecated and will be removed in a future version. "
    "Citation rules are now embedded in agent-specific prompts.",
    DeprecationWarning,
    stacklevel=2,
)

CITATION_REQUIRED = ""
