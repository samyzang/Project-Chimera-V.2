"""Errors raised by the entities and treasury modules."""

from __future__ import annotations

from chimera.core.errors import ChimeraError, ExternalToolError


class ForbiddenEntityReasonError(ChimeraError):
    """A new entity was requested for a reason that is not allowlisted, or a forbidden one."""

    def __init__(self, reasons: list[str]) -> None:
        self.reasons = reasons
        super().__init__("; ".join(reasons))


class ProviderError(ExternalToolError):
    """A formation or bank provider refused or failed a request."""


class ActionStateError(ChimeraError):
    """An action, step or transfer is not in a state that allows the requested change."""


class ActionInputError(ChimeraError):
    """The request is well formed but its content cannot be accepted (HTTP 422)."""


class EntityNotFoundError(ChimeraError):
    """An entity, action, step, account or transfer does not exist (HTTP 404)."""
