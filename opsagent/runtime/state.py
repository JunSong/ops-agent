"""任务状态机：规定“什么阶段允许发生什么”。

对应课程：第 18 课、第 39 课；状态名沿用第 81 课，并按第 79 课流程图补上
QUEUED（排队）、NEEDS_INFO（请求补充信息）、HANDED_OFF（转人工）。
"""

from enum import Enum


class State(str, Enum):
    QUEUED = "QUEUED"
    COLLECTING = "COLLECTING"
    DRAFTING = "DRAFTING"
    NEEDS_INFO = "NEEDS_INFO"
    PENDING_REVIEW = "PENDING_REVIEW"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    HANDED_OFF = "HANDED_OFF"
    DENIED = "DENIED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class Event(str, Enum):
    START = "START"
    EVIDENCE_READY = "EVIDENCE_READY"
    NEED_INFO = "NEED_INFO"
    SUPPLEMENT = "SUPPLEMENT"
    HAND_OFF = "HAND_OFF"
    REPORT_VALIDATED = "REPORT_VALIDATED"
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    DENY = "DENY"
    FAIL = "FAIL"
    CANCEL = "CANCEL"


TRANSITIONS = {
    (State.QUEUED, Event.START): State.COLLECTING,
    (State.QUEUED, Event.DENY): State.DENIED,
    (State.QUEUED, Event.FAIL): State.FAILED,
    (State.QUEUED, Event.CANCEL): State.CANCELLED,
    (State.COLLECTING, Event.EVIDENCE_READY): State.DRAFTING,
    (State.COLLECTING, Event.NEED_INFO): State.NEEDS_INFO,
    (State.COLLECTING, Event.HAND_OFF): State.HANDED_OFF,
    (State.COLLECTING, Event.DENY): State.DENIED,
    (State.COLLECTING, Event.FAIL): State.FAILED,
    (State.COLLECTING, Event.CANCEL): State.CANCELLED,
    (State.NEEDS_INFO, Event.SUPPLEMENT): State.QUEUED,
    (State.NEEDS_INFO, Event.CANCEL): State.CANCELLED,
    (State.DRAFTING, Event.REPORT_VALIDATED): State.PENDING_REVIEW,
    (State.DRAFTING, Event.DENY): State.DENIED,
    (State.DRAFTING, Event.FAIL): State.FAILED,
    (State.DRAFTING, Event.CANCEL): State.CANCELLED,
    (State.PENDING_REVIEW, Event.APPROVE): State.APPROVED,
    (State.PENDING_REVIEW, Event.REJECT): State.REJECTED,
}

RUNNING = (State.COLLECTING, State.DRAFTING)


class InvalidTransition(Exception):
    pass


def next_state(current: State, event: Event) -> State:
    target = TRANSITIONS.get((current, event))
    if target is None:
        raise InvalidTransition(f"{current.value} + {event.value}")
    return target
