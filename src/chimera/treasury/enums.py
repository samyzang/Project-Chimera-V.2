"""Enumerations for bank accounts, transfer rules and transfers."""

from __future__ import annotations

from enum import StrEnum


class BankProviderKind(StrEnum):
    MERCURY = "MERCURY"
    MANUAL = "MANUAL"


class AccountPurpose(StrEnum):
    OPERATING = "OPERATING"
    TAX_RESERVE = "TAX_RESERVE"
    PAYROLL = "PAYROLL"
    SAM_REMITTANCE = "SAM_REMITTANCE"


class TransferRuleKind(StrEnum):
    """PERCENT_OF_DEPOSIT: {"percent": "30"}. SWEEP_ABOVE_BALANCE: {"keep_balance": "10000"}."""

    PERCENT_OF_DEPOSIT = "PERCENT_OF_DEPOSIT"
    SWEEP_ABOVE_BALANCE = "SWEEP_ABOVE_BALANCE"


class TransferRuleStatus(StrEnum):
    PROPOSED = "PROPOSED"
    ACTIVE = "ACTIVE"
    PAUSED = "PAUSED"


class TransferStatus(StrEnum):
    PROPOSED = "PROPOSED"
    APPROVED = "APPROVED"
    SENT = "SENT"
    SETTLED = "SETTLED"
    FAILED = "FAILED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class TransferOrigin(StrEnum):
    RULE = "RULE"
    REQUEST = "REQUEST"


class TransferCharacter(StrEnum):
    """The legal character of a transfer. Only OWN_ACCOUNT can ever be autonomous."""

    OWN_ACCOUNT = "OWN_ACCOUNT"
    OWNER_DRAW = "OWNER_DRAW"
    INTERCOMPANY = "INTERCOMPANY"
    THIRD_PARTY = "THIRD_PARTY"
    TAX_PAYMENT = "TAX_PAYMENT"
    PAYROLL = "PAYROLL"


class PaymentRail(StrEnum):
    """INTERNAL: book transfer between one entity's own accounts at one bank."""

    INTERNAL = "INTERNAL"
    ACH = "ACH"
    WIRE = "WIRE"
    RTP = "RTP"
