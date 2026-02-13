"""
Cross-system prescription reconciliation engine.

Identifies duplicate medication entries across VistA and Oracle Health records
during the 37-day cutover windows and provides confidence-scored match results.
"""

from dataclasses import dataclass, field
from datetime import date, timedelta
from enum import Enum
from typing import Any, Optional

from .field_mapping import DataSource, _normalize_drug_name, _normalize_date


class MatchConfidence(Enum):
    EXACT = "exact_match"
    PROBABLE = "probable_match"
    POSSIBLE = "possible_match"
    NO_MATCH = "no_match"


class DuplicateType(Enum):
    TRANSFERRED_DUPLICATE = "transferred_duplicate"
    CONCURRENT_ACTIVE = "concurrent_active"
    STALE_VISTA_RECORD = "stale_vista_record"
    PRESCRIPTION_NUMBER_CHANGE = "rx_number_change"
    UNKNOWN = "unknown"


class ReconciliationAction(Enum):
    KEEP_ORACLE = "keep_oracle_health"
    KEEP_VISTA = "keep_vista"
    MERGE_RECORDS = "merge_records"
    MANUAL_REVIEW = "manual_review"
    FLAG_FOR_PHARMACIST = "flag_for_pharmacist"
    NO_ACTION = "no_action"


@dataclass
class MedicationRecord:
    record_id: str
    source: DataSource
    prescription_name: str
    prescription_number: str
    ndc: str
    ordered_date: str
    dispensed_date: str
    status: str
    refills_remaining: int
    expiration_date: str
    facility_name: str
    facility_vha_id: str
    sig: str
    quantity: int
    provider_first_name: str
    provider_last_name: str
    indication_for_use: str = ""
    prescription_source: str = "RX"
    category: str = "Rx Medication"

    @property
    def normalized_name(self) -> str:
        return _normalize_drug_name(self.prescription_name)

    @property
    def provider_full_name(self) -> str:
        return f"{self.provider_last_name}, {self.provider_first_name}".strip(", ")

    def to_dict(self) -> dict[str, Any]:
        return {
            "record_id": self.record_id,
            "source": self.source.value,
            "prescription_name": self.prescription_name,
            "prescription_number": self.prescription_number,
            "ndc": self.ndc,
            "ordered_date": self.ordered_date,
            "dispensed_date": self.dispensed_date,
            "status": self.status,
            "refills_remaining": self.refills_remaining,
            "expiration_date": self.expiration_date,
            "facility_name": self.facility_name,
            "facility_vha_id": self.facility_vha_id,
            "sig": self.sig,
            "quantity": self.quantity,
            "provider": self.provider_full_name,
            "indication_for_use": self.indication_for_use,
            "category": self.category,
        }

    def to_api_dict(self) -> dict[str, Any]:
        return {
            "prescriptionName": self.prescription_name,
            "prescriptionId": self.record_id,
            "prescriptionNumber": self.prescription_number,
            "orderedDate": self.ordered_date,
            "sortedDispensedDate": self.dispensed_date,
            "dispStatus": self.status,
            "refillRemaining": self.refills_remaining,
            "expirationDate": self.expiration_date,
            "facilityName": self.facility_name,
            "sig": self.sig,
            "indicationForUse": self.indication_for_use,
            "quantity": self.quantity,
            "providerFirstName": self.provider_first_name,
            "providerLastName": self.provider_last_name,
        }


@dataclass
class MatchResult:
    vista_record: MedicationRecord
    oracle_record: MedicationRecord
    confidence: MatchConfidence
    score: float
    duplicate_type: DuplicateType
    matching_factors: list[str]
    differing_factors: list[str]

    def to_dict(self) -> dict[str, Any]:
        return {
            "vista_record_id": self.vista_record.record_id,
            "oracle_record_id": self.oracle_record.record_id,
            "medication_name": self.vista_record.prescription_name,
            "confidence": self.confidence.value,
            "score": round(self.score, 2),
            "duplicate_type": self.duplicate_type.value,
            "matching_factors": self.matching_factors,
            "differing_factors": self.differing_factors,
        }


@dataclass
class Recommendation:
    action: ReconciliationAction
    primary_record_source: Optional[DataSource]
    reason: str
    priority: int
    additional_notes: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "action": self.action.value,
            "primary_record_source": self.primary_record_source.value if self.primary_record_source else None,
            "reason": self.reason,
            "priority": self.priority,
            "additional_notes": self.additional_notes,
        }


@dataclass
class ReconciliationResult:
    match: MatchResult
    recommendation: Recommendation

    def to_dict(self) -> dict[str, Any]:
        return {
            "match": self.match.to_dict(),
            "recommendation": self.recommendation.to_dict(),
        }


MATCH_WEIGHTS = {
    "drug_name": 0.30,
    "ndc": 0.20,
    "sig": 0.15,
    "quantity": 0.10,
    "provider": 0.10,
    "ordered_date": 0.10,
    "facility": 0.05,
}


def _compute_match_score(
    vista: MedicationRecord,
    oracle: MedicationRecord,
) -> tuple[float, list[str], list[str]]:
    score = 0.0
    matching: list[str] = []
    differing: list[str] = []

    if vista.normalized_name == oracle.normalized_name:
        score += MATCH_WEIGHTS["drug_name"]
        matching.append("drug_name (exact)")
    elif _partial_drug_match(vista.normalized_name, oracle.normalized_name):
        score += MATCH_WEIGHTS["drug_name"] * 0.7
        matching.append("drug_name (partial)")
    else:
        differing.append("drug_name")

    if vista.ndc and oracle.ndc and vista.ndc == oracle.ndc:
        score += MATCH_WEIGHTS["ndc"]
        matching.append("ndc")
    elif vista.ndc and oracle.ndc:
        differing.append("ndc")

    vista_sig = vista.sig.strip().upper()
    oracle_sig = oracle.sig.strip().upper()
    if vista_sig and oracle_sig and vista_sig == oracle_sig:
        score += MATCH_WEIGHTS["sig"]
        matching.append("sig (exact)")
    elif vista_sig and oracle_sig and _partial_sig_match(vista_sig, oracle_sig):
        score += MATCH_WEIGHTS["sig"] * 0.6
        matching.append("sig (partial)")
    elif vista_sig and oracle_sig:
        differing.append("sig")

    if vista.quantity == oracle.quantity:
        score += MATCH_WEIGHTS["quantity"]
        matching.append("quantity")
    else:
        differing.append("quantity")

    vista_provider = vista.provider_full_name.upper()
    oracle_provider = oracle.provider_full_name.upper()
    if vista_provider and oracle_provider and vista_provider == oracle_provider:
        score += MATCH_WEIGHTS["provider"]
        matching.append("provider")
    elif vista_provider and oracle_provider:
        differing.append("provider")

    vista_date = _normalize_date(vista.ordered_date)
    oracle_date = _normalize_date(oracle.ordered_date)
    if vista_date and oracle_date:
        if vista_date == oracle_date:
            score += MATCH_WEIGHTS["ordered_date"]
            matching.append("ordered_date (exact)")
        elif _dates_within_days(vista_date, oracle_date, 7):
            score += MATCH_WEIGHTS["ordered_date"] * 0.5
            matching.append("ordered_date (within 7 days)")
        else:
            differing.append("ordered_date")

    if vista.facility_vha_id == oracle.facility_vha_id:
        score += MATCH_WEIGHTS["facility"]
        matching.append("facility")
    else:
        differing.append("facility")

    return score, matching, differing


def _partial_drug_match(name_a: str, name_b: str) -> bool:
    tokens_a = set(name_a.split())
    tokens_b = set(name_b.split())
    if not tokens_a or not tokens_b:
        return False
    overlap = tokens_a & tokens_b
    shorter = min(len(tokens_a), len(tokens_b))
    return len(overlap) / shorter >= 0.6


def _partial_sig_match(sig_a: str, sig_b: str) -> bool:
    tokens_a = set(sig_a.split())
    tokens_b = set(sig_b.split())
    if not tokens_a or not tokens_b:
        return False
    overlap = tokens_a & tokens_b
    shorter = min(len(tokens_a), len(tokens_b))
    return len(overlap) / shorter >= 0.5


def _dates_within_days(date_a: str, date_b: str, max_days: int) -> bool:
    try:
        d_a = date.fromisoformat(date_a[:10])
        d_b = date.fromisoformat(date_b[:10])
        return abs((d_a - d_b).days) <= max_days
    except (ValueError, IndexError):
        return False


def _classify_confidence(score: float) -> MatchConfidence:
    if score >= 0.80:
        return MatchConfidence.EXACT
    if score >= 0.55:
        return MatchConfidence.PROBABLE
    if score >= 0.35:
        return MatchConfidence.POSSIBLE
    return MatchConfidence.NO_MATCH


def _classify_duplicate_type(
    vista: MedicationRecord,
    oracle: MedicationRecord,
    confidence: MatchConfidence,
) -> DuplicateType:
    if confidence == MatchConfidence.NO_MATCH:
        return DuplicateType.UNKNOWN

    if vista.prescription_number != oracle.prescription_number:
        if vista.normalized_name == oracle.normalized_name:
            return DuplicateType.PRESCRIPTION_NUMBER_CHANGE

    if vista.status.lower() in ("active", "refill in process") and oracle.status.lower() in ("active", "refill in process"):
        return DuplicateType.CONCURRENT_ACTIVE

    if vista.status.lower() in ("expired", "discontinued", "inactive") and oracle.status.lower() == "active":
        return DuplicateType.STALE_VISTA_RECORD

    return DuplicateType.TRANSFERRED_DUPLICATE


def _generate_recommendation(
    match: MatchResult,
) -> Recommendation:
    vista = match.vista_record
    oracle = match.oracle_record

    if match.confidence == MatchConfidence.NO_MATCH:
        return Recommendation(
            action=ReconciliationAction.NO_ACTION,
            primary_record_source=None,
            reason="No duplicate detected; records represent different medications.",
            priority=0,
        )

    if match.duplicate_type == DuplicateType.STALE_VISTA_RECORD:
        return Recommendation(
            action=ReconciliationAction.KEEP_ORACLE,
            primary_record_source=DataSource.ORACLE_HEALTH,
            reason=(
                "VistA record is inactive/expired while Oracle Health record is active. "
                "Post-cutover, Oracle Health is the authoritative source. "
                "VistA record can be archived after SCDF migration verification."
            ),
            priority=2,
            additional_notes=[
                "Verify SCDF is routing medication requests to Oracle Health for this facility.",
                "Confirm patient can successfully refill through the Oracle Health pathway.",
            ],
        )

    if match.duplicate_type == DuplicateType.CONCURRENT_ACTIVE:
        return Recommendation(
            action=ReconciliationAction.FLAG_FOR_PHARMACIST,
            primary_record_source=None,
            reason=(
                "Both VistA and Oracle Health records are active for the same medication. "
                "This is a patient safety concern requiring pharmacist review to prevent "
                "double-dispensing during the cutover window."
            ),
            priority=1,
            additional_notes=[
                "HIGH PRIORITY: Concurrent active prescriptions may lead to duplicate fills.",
                "Pharmacist must verify which record is authoritative before processing refills.",
                "Once confirmed, deactivate the non-authoritative record.",
            ],
        )

    if match.duplicate_type == DuplicateType.PRESCRIPTION_NUMBER_CHANGE:
        return Recommendation(
            action=ReconciliationAction.MERGE_RECORDS,
            primary_record_source=DataSource.ORACLE_HEALTH,
            reason=(
                "Same medication with different prescription numbers across systems. "
                "This is expected during cutover as Rx numbers change during EHR transition. "
                "Oracle Health record should be the primary going forward; link VistA history."
            ),
            priority=3,
            additional_notes=[
                "Patient will see duplicate medication cards with different Rx numbers.",
                "SCDF should combine these into a unified view after transition completes.",
                "Retain VistA Rx history for continuity of care documentation.",
            ],
        )

    if match.confidence == MatchConfidence.POSSIBLE:
        return Recommendation(
            action=ReconciliationAction.MANUAL_REVIEW,
            primary_record_source=None,
            reason=(
                "Low-confidence match detected. Records share some attributes but "
                "diverge on key fields. Manual review needed to determine if these "
                "represent the same prescription across systems."
            ),
            priority=4,
            additional_notes=[
                f"Matching factors: {', '.join(match.matching_factors)}",
                f"Differing factors: {', '.join(match.differing_factors)}",
            ],
        )

    return Recommendation(
        action=ReconciliationAction.KEEP_ORACLE,
        primary_record_source=DataSource.ORACLE_HEALTH,
        reason=(
            "Post-cutover transferred duplicate detected. Oracle Health is the "
            "authoritative source after facility migration. VistA record represents "
            "the pre-migration state."
        ),
        priority=3,
        additional_notes=[
            "Standard cutover duplicate. SCDF will handle deduplication in combined view.",
            "VistA record retained in MHV database for historical reference.",
        ],
    )


def reconcile_pair(
    vista_record: MedicationRecord,
    oracle_record: MedicationRecord,
) -> ReconciliationResult:
    score, matching, differing = _compute_match_score(vista_record, oracle_record)
    confidence = _classify_confidence(score)
    dup_type = _classify_duplicate_type(vista_record, oracle_record, confidence)

    match_result = MatchResult(
        vista_record=vista_record,
        oracle_record=oracle_record,
        confidence=confidence,
        score=score,
        duplicate_type=dup_type,
        matching_factors=matching,
        differing_factors=differing,
    )

    recommendation = _generate_recommendation(match_result)
    return ReconciliationResult(match=match_result, recommendation=recommendation)


def reconcile_medication_lists(
    vista_records: list[MedicationRecord],
    oracle_records: list[MedicationRecord],
    min_confidence: MatchConfidence = MatchConfidence.POSSIBLE,
) -> list[ReconciliationResult]:
    results: list[ReconciliationResult] = []
    matched_oracle_ids: set[str] = set()

    confidence_order = {
        MatchConfidence.EXACT: 0,
        MatchConfidence.PROBABLE: 1,
        MatchConfidence.POSSIBLE: 2,
        MatchConfidence.NO_MATCH: 3,
    }
    min_level = confidence_order.get(min_confidence, 2)

    all_pairs: list[ReconciliationResult] = []
    for vista_rec in vista_records:
        for oracle_rec in oracle_records:
            result = reconcile_pair(vista_rec, oracle_rec)
            if confidence_order.get(result.match.confidence, 3) <= min_level:
                all_pairs.append(result)

    all_pairs.sort(key=lambda r: r.match.score, reverse=True)

    matched_vista_ids: set[str] = set()
    for pair in all_pairs:
        v_id = pair.match.vista_record.record_id
        o_id = pair.match.oracle_record.record_id
        if v_id not in matched_vista_ids and o_id not in matched_oracle_ids:
            results.append(pair)
            matched_vista_ids.add(v_id)
            matched_oracle_ids.add(o_id)

    results.sort(key=lambda r: r.recommendation.priority)
    return results
