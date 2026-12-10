"""Module 2 exceptions. All derive from :class:`~chimera.core.errors.ChimeraError`."""

from __future__ import annotations

from chimera.core.errors import ChimeraError


class VaultError(ChimeraError):
    """The professional-history vault is missing or invalid."""


class FalseStatementError(ChimeraError):
    """A draft contains a statement denying outside work or claiming exclusivity.

    Such statements turn a contract question into a false statement, so the
    drafter refuses them outright rather than passing them to the user.
    """

    def __init__(self, statements: list[str]) -> None:
        self.statements = statements
        joined = "; ".join(repr(s) for s in statements)
        super().__init__(
            "refusing draft: it denies or hides other employment, which may be a false "
            f"statement. Offending text: {joined}"
        )


class UngroundedClaimError(ChimeraError):
    """A drafted claim does not cite at least one verified vault fact."""

    def __init__(self, claims: list[str]) -> None:
        self.claims = claims
        super().__init__(
            "refusing draft: claims not backed by a verified vault fact: "
            + "; ".join(repr(c) for c in claims)
        )


class SubmissionNotConfirmedError(ChimeraError):
    """An application was marked submitted without the user's explicit confirmation."""


class FormFillRefusedError(ChimeraError):
    """The assisted form filler will not act on this page or element."""


class CaptchaDetectedError(FormFillRefusedError):
    """A CAPTCHA is on the page. Control goes back to the user; it is never solved."""
