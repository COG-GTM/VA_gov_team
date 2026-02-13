"""
Facility cutover window management for the VistA-to-Oracle Health EHR transition.

Tracks all Round 1-4 facility transitions with exact dates, VHA_IDs, and T-offset
calculations for medication functionality changes during the 37-day downtime windows.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Optional


class TransitionRound(Enum):
    ROUND_1 = 1
    ROUND_2 = 2
    ROUND_3 = 3
    ROUND_4 = 4


class CutoverPhase(Enum):
    PRE_TRANSITION = "pre_transition"
    WARNING_PERIOD = "warning_period"
    REFILL_BLOCKED = "refill_blocked"
    ACTIVE_DOWNTIME = "active_downtime"
    RESTORATION = "restoration"
    POST_TRANSITION = "post_transition"


@dataclass(frozen=True)
class Facility:
    name: str
    location: str
    visn: int
    vha_id: str
    transition_round: TransitionRound
    go_live_date: date

    @property
    def warning_start(self) -> date:
        return self.go_live_date - timedelta(days=45)

    @property
    def renewal_blocked_start(self) -> date:
        return self.go_live_date - timedelta(days=6)

    @property
    def refill_blocked_start(self) -> date:
        return self.go_live_date - timedelta(days=3)

    @property
    def downtime_start(self) -> date:
        return self.go_live_date - timedelta(days=30)

    @property
    def restoration_date(self) -> date:
        return self.go_live_date + timedelta(days=2)

    @property
    def full_restoration_date(self) -> date:
        return self.go_live_date + timedelta(days=7)

    def get_phase(self, check_date: date) -> CutoverPhase:
        if check_date < self.warning_start:
            return CutoverPhase.PRE_TRANSITION
        if check_date < self.refill_blocked_start:
            return CutoverPhase.WARNING_PERIOD
        if check_date < self.go_live_date:
            return CutoverPhase.REFILL_BLOCKED
        if check_date < self.restoration_date:
            return CutoverPhase.ACTIVE_DOWNTIME
        if check_date <= self.full_restoration_date:
            return CutoverPhase.RESTORATION
        return CutoverPhase.POST_TRANSITION

    def t_offset(self, check_date: date) -> int:
        return (check_date - self.go_live_date).days

    def is_in_duplicate_risk_window(self, check_date: date) -> bool:
        return self.restoration_date <= check_date <= self.full_restoration_date + timedelta(days=30)


FACILITIES: list[Facility] = [
    Facility("VA Detroit Healthcare System", "Detroit, MI", 10, "VHA_553", TransitionRound.ROUND_1, date(2026, 4, 11)),
    Facility("VA Saginaw Healthcare System", "Saginaw, MI", 10, "VHA_655", TransitionRound.ROUND_1, date(2026, 4, 11)),
    Facility("VA Ann Arbor Healthcare System", "Ann Arbor, MI", 10, "VHA_506", TransitionRound.ROUND_1, date(2026, 4, 11)),
    Facility("VA Battle Creek Medical Center", "Battle Creek, MI", 10, "VHA_515", TransitionRound.ROUND_1, date(2026, 4, 11)),
    Facility("Dayton VA Medical Center", "Dayton, OH", 10, "VHA_552", TransitionRound.ROUND_2, date(2026, 6, 6)),
    Facility("Chillicothe VA Medical Center", "Chillicothe, OH", 10, "VHA_538", TransitionRound.ROUND_2, date(2026, 6, 6)),
    Facility("Cincinnati VA Medical Center", "Cincinnati, OH", 10, "VHA_539", TransitionRound.ROUND_2, date(2026, 6, 6)),
    Facility("Cincinnati VA Medical Center - Fort Thomas", "Fort Thomas, KY", 10, "VHA_539A4", TransitionRound.ROUND_2, date(2026, 6, 6)),
    Facility("Richard L. Roudebush VA Medical Center", "Indianapolis, IN", 10, "VHA_583", TransitionRound.ROUND_3, date(2026, 8, 22)),
    Facility("Marion VA Medical Center", "Marion, IN", 10, "VHA_610", TransitionRound.ROUND_3, date(2026, 8, 22)),
    Facility("Fort Wayne VA Medical Center", "Fort Wayne, IN", 10, "VHA_610A4", TransitionRound.ROUND_3, date(2026, 8, 22)),
    Facility("Louis Stokes Cleveland VA Medical Center", "Cleveland, OH", 10, "VHA_541", TransitionRound.ROUND_4, date(2026, 10, 24)),
    Facility("VA Alaska Healthcare System", "Anchorage, AK", 20, "VHA_463", TransitionRound.ROUND_4, date(2026, 10, 24)),
]


def get_facility_by_vha_id(vha_id: str) -> Optional[Facility]:
    for facility in FACILITIES:
        if facility.vha_id == vha_id:
            return facility
    return None


def get_facilities_by_round(transition_round: TransitionRound) -> list[Facility]:
    return [f for f in FACILITIES if f.transition_round == transition_round]


def get_facilities_in_duplicate_risk(check_date: date) -> list[Facility]:
    return [f for f in FACILITIES if f.is_in_duplicate_risk_window(check_date)]


def get_active_cutover_facilities(check_date: date) -> list[Facility]:
    return [
        f for f in FACILITIES
        if f.get_phase(check_date) in (
            CutoverPhase.REFILL_BLOCKED,
            CutoverPhase.ACTIVE_DOWNTIME,
            CutoverPhase.RESTORATION,
        )
    ]


@dataclass
class FacilityStatus:
    facility: Facility
    check_date: date
    phase: CutoverPhase
    t_offset: int
    duplicate_risk: bool
    warnings: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {
            "facility_name": self.facility.name,
            "vha_id": self.facility.vha_id,
            "location": self.facility.location,
            "transition_round": self.facility.transition_round.value,
            "go_live_date": self.facility.go_live_date.isoformat(),
            "check_date": self.check_date.isoformat(),
            "phase": self.phase.value,
            "t_offset": self.t_offset,
            "duplicate_risk": self.duplicate_risk,
            "warnings": self.warnings,
        }


def assess_facility(vha_id: str, check_date: date) -> Optional[FacilityStatus]:
    facility = get_facility_by_vha_id(vha_id)
    if not facility:
        return None

    phase = facility.get_phase(check_date)
    t_off = facility.t_offset(check_date)
    dup_risk = facility.is_in_duplicate_risk_window(check_date)

    warnings: list[str] = []
    if phase == CutoverPhase.WARNING_PERIOD:
        warnings.append(
            f"Facility entering maintenance window on {facility.go_live_date.isoformat()}. "
            f"Refills will be blocked starting {facility.refill_blocked_start.isoformat()}."
        )
    elif phase == CutoverPhase.REFILL_BLOCKED:
        warnings.append("Medication refills and renewals are currently blocked for this facility.")
    elif phase == CutoverPhase.ACTIVE_DOWNTIME:
        warnings.append("Facility is in active EHR transition downtime. No medication actions available.")
    elif phase == CutoverPhase.RESTORATION:
        warnings.append(
            "Facility transitioning to Oracle Health. Duplicate medication records expected. "
            "Rx numbers have changed; medication cards may show transferred and new entries."
        )

    if dup_risk:
        warnings.append("DUPLICATE RISK: This facility is in the post-cutover window where duplicate medication records are expected.")

    return FacilityStatus(
        facility=facility,
        check_date=check_date,
        phase=phase,
        t_offset=t_off,
        duplicate_risk=dup_risk,
        warnings=warnings,
    )
