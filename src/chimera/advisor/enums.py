"""Enumerations for the Advisor (Module 7), persisted as PostgreSQL enums."""

from __future__ import annotations

from enum import StrEnum


class TopicKind(StrEnum):
    """What a standing research topic watches; decides how its brief is built."""

    DEPENDENCY_WATCH = "DEPENDENCY_WATCH"
    FACT_WATCH = "FACT_WATCH"
    NEW_TOOLS = "NEW_TOOLS"
    RESEARCH_GAPS = "RESEARCH_GAPS"
    CUSTOM = "CUSTOM"


class RunStatus(StrEnum):
    QUEUED = "QUEUED"
    RUNNING = "RUNNING"
    COMPLETED = "COMPLETED"
    STOPPED = "STOPPED"  # a cap, the enabled flag or the model ended it early
    FAILED = "FAILED"


class RunTrigger(StrEnum):
    SCHEDULE = "SCHEDULE"
    MANUAL = "MANUAL"
    ADVISOR = "ADVISOR"  # queued from the advisor chat


class FindingKind(StrEnum):
    SECURITY = "SECURITY"
    FACT_CHANGE = "FACT_CHANGE"
    NEW_TOOL = "NEW_TOOL"
    IMPROVEMENT = "IMPROVEMENT"
    DEPRECATION = "DEPRECATION"


class Effort(StrEnum):
    SMALL = "SMALL"
    MEDIUM = "MEDIUM"
    LARGE = "LARGE"


class Risk(StrEnum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class ProposalStatus(StrEnum):
    NEW = "NEW"
    ACCEPTED = "ACCEPTED"
    REJECTED = "REJECTED"
    DONE = "DONE"
    SNOOZED = "SNOOZED"


class ProposalOrigin(StrEnum):
    USER = "USER"
    AUTO_SECURITY = "AUTO_SECURITY"


class MessageRole(StrEnum):
    USER = "USER"
    ASSISTANT = "ASSISTANT"
