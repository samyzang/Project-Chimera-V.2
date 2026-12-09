"""Domain exceptions. API handlers translate these into HTTP responses."""

from __future__ import annotations


class ChimeraError(Exception):
    """Base class for all expected, domain-level failures."""


class ComplianceViolationError(ChimeraError):
    """A GovCon solicitation failed the compliance gate and must not be pursued."""

    def __init__(self, solicitation_id: str, reasons: list[str]) -> None:
        self.solicitation_id = solicitation_id
        self.reasons = reasons
        super().__init__(f"solicitation {solicitation_id} is not eligible: {'; '.join(reasons)}")


class PromptNotFoundError(ChimeraError):
    """A prompt template was requested that does not exist in ``prompts/``."""


class LLMError(ChimeraError):
    """An LLM call failed or returned output that could not be used."""


class LLMRefusalError(LLMError):
    """The model declined the request (``stop_reason == 'refusal'``)."""


class DataPolicyError(ChimeraError):
    """An operation would send a workload's data somewhere its policy forbids."""


class ExternalToolError(ChimeraError):
    """An external dependency (ruflo CLI, Hindsight, Docker, ...) failed."""
