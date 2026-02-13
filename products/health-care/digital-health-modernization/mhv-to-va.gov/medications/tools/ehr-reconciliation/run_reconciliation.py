#!/usr/bin/env python3
"""
EHR Data Mapping Validation & Cross-System Prescription Reconciliation Tool

CLI entry point that demonstrates:
1. Validating data mapping between VistA and Oracle Health medication records
2. Identifying duplicate medication entries during the 37-day cutover windows
3. Providing reconciliation recommendations based on SCDF data integration patterns
4. Targeting specific facilities and VHA_IDs from the Round 1-4 transition schedule

Usage:
    python -m medications.tools.ehr-reconciliation.run_reconciliation [--facility VHA_ID] [--round N] [--date YYYY-MM-DD]
"""

import argparse
import json
import sys
from datetime import date, timedelta
from typing import Optional

from .facility_cutover import (
    FACILITIES,
    CutoverPhase,
    FacilityStatus,
    TransitionRound,
    assess_facility,
    get_facilities_by_round,
    get_facilities_in_duplicate_risk,
)
from .field_mapping import (
    MEDICATION_FIELD_MAPPINGS,
    DataSource,
    MappingValidationReport,
    validate_medication_mapping,
)
from .reconciliation import (
    MatchConfidence,
    ReconciliationResult,
    reconcile_medication_lists,
)
from .sample_data import generate_facility_scenario


SEPARATOR = "=" * 80
SUB_SEPARATOR = "-" * 60


def print_header(title: str) -> None:
    print(f"\n{SEPARATOR}")
    print(f"  {title}")
    print(SEPARATOR)


def print_section(title: str) -> None:
    print(f"\n{SUB_SEPARATOR}")
    print(f"  {title}")
    print(SUB_SEPARATOR)


def run_facility_assessment(
    vha_ids: list[str],
    check_date: date,
) -> list[FacilityStatus]:
    print_header("FACILITY CUTOVER STATUS ASSESSMENT")
    print(f"  Assessment Date: {check_date.isoformat()}")
    print(f"  Facilities: {len(vha_ids)}")

    statuses: list[FacilityStatus] = []
    for vha_id in vha_ids:
        status = assess_facility(vha_id, check_date)
        if status is None:
            print(f"\n  [WARN] Facility {vha_id} not found in transition schedule.")
            continue
        statuses.append(status)

        phase_emoji = {
            CutoverPhase.PRE_TRANSITION: "[ ]",
            CutoverPhase.WARNING_PERIOD: "[!]",
            CutoverPhase.REFILL_BLOCKED: "[X]",
            CutoverPhase.ACTIVE_DOWNTIME: "[X]",
            CutoverPhase.RESTORATION: "[~]",
            CutoverPhase.POST_TRANSITION: "[+]",
        }

        print(f"\n  {phase_emoji.get(status.phase, '[ ]')} {status.facility.name} ({vha_id})")
        print(f"      Phase: {status.phase.value}")
        print(f"      Go-live: {status.facility.go_live_date.isoformat()}")
        print(f"      T-offset: T{'+' if status.t_offset >= 0 else ''}{status.t_offset}")
        print(f"      Duplicate Risk: {'YES' if status.duplicate_risk else 'No'}")
        for warning in status.warnings:
            print(f"      >> {warning}")

    return statuses


def run_mapping_validation(
    vista_records: list[dict],
    oracle_records: list[dict],
) -> list[MappingValidationReport]:
    print_header("EHR DATA MAPPING VALIDATION")
    print(f"  Validating {len(MEDICATION_FIELD_MAPPINGS)} field mappings between VistA and Oracle Health")
    print(f"  Record pairs to validate: {min(len(vista_records), len(oracle_records))}")

    reports: list[MappingValidationReport] = []
    for i, (v_rec, o_rec) in enumerate(zip(vista_records, oracle_records)):
        report = validate_medication_mapping(v_rec, o_rec)
        reports.append(report)

        med_name = v_rec.get("prescriptionName", o_rec.get("prescriptionName", "Unknown"))
        validity = "VALID" if report.is_valid else "ISSUES FOUND"

        print(f"\n  [{i+1}] {med_name}")
        print(f"      Status: {validity}")
        print(f"      Coverage: {report.coverage_pct:.1f}%  ({report.mapped_count}/{report.total_fields} fields mapped)")
        if report.missing_count > 0:
            print(f"      Missing: {report.missing_count} required field(s)")
        if report.type_mismatch_count > 0:
            print(f"      Type Mismatches: {report.type_mismatch_count}")
        if report.value_mismatch_count > 0:
            print(f"      Value Mismatches: {report.value_mismatch_count}")

        for result in report.field_results:
            if result.status.value in ("missing", "type_mismatch", "value_mismatch"):
                print(f"        - {result.message}")

    if reports:
        avg_coverage = sum(r.coverage_pct for r in reports) / len(reports)
        total_issues = sum(r.missing_count + r.type_mismatch_count for r in reports)
        print(f"\n  SUMMARY: Avg coverage {avg_coverage:.1f}%, Total critical issues: {total_issues}")

    return reports


def run_reconciliation(
    vista_records: list,
    oracle_records: list,
    facility_name: str,
) -> list[ReconciliationResult]:
    print_header(f"PRESCRIPTION RECONCILIATION: {facility_name}")
    print(f"  VistA records: {len(vista_records)}")
    print(f"  Oracle Health records: {len(oracle_records)}")

    results = reconcile_medication_lists(vista_records, oracle_records)

    if not results:
        print("\n  No duplicate medication entries detected.")
        return results

    print(f"\n  Duplicate pairs identified: {len(results)}")

    priority_labels = {1: "CRITICAL", 2: "HIGH", 3: "MEDIUM", 4: "LOW", 0: "INFO"}

    by_confidence: dict[str, int] = {}
    by_action: dict[str, int] = {}

    for i, result in enumerate(results):
        match = result.match
        rec = result.recommendation
        confidence_key = match.confidence.value
        by_confidence[confidence_key] = by_confidence.get(confidence_key, 0) + 1
        action_key = rec.action.value
        by_action[action_key] = by_action.get(action_key, 0) + 1

        priority_label = priority_labels.get(rec.priority, "INFO")

        print(f"\n  [{priority_label}] Pair {i+1}: {match.vista_record.prescription_name}")
        print(f"      Confidence: {match.confidence.value} (score: {match.score:.2f})")
        print(f"      Duplicate Type: {match.duplicate_type.value}")
        print(f"      VistA Rx#: {match.vista_record.prescription_number} | Status: {match.vista_record.status}")
        print(f"      Oracle Rx#: {match.oracle_record.prescription_number} | Status: {match.oracle_record.status}")
        print(f"      Matching: {', '.join(match.matching_factors)}")
        if match.differing_factors:
            print(f"      Differing: {', '.join(match.differing_factors)}")
        print(f"      Action: {rec.action.value}")
        print(f"      Reason: {rec.reason[:120]}...")
        for note in rec.additional_notes:
            print(f"        >> {note}")

    print_section("RECONCILIATION SUMMARY")
    print("  By Confidence Level:")
    for conf, count in sorted(by_confidence.items()):
        print(f"    {conf}: {count}")
    print("  By Recommended Action:")
    for action, count in sorted(by_action.items()):
        print(f"    {action}: {count}")

    return results


def run_full_assessment(
    target_vha_ids: list[str],
    check_date: date,
    output_json: bool = False,
) -> dict:
    all_results: dict = {
        "assessment_date": check_date.isoformat(),
        "tool_version": "1.0.0",
        "facilities": [],
    }

    statuses = run_facility_assessment(target_vha_ids, check_date)

    for status in statuses:
        vha_id = status.facility.vha_id
        facility_result: dict = {
            "facility_status": status.to_dict(),
            "mapping_validation": [],
            "reconciliation": [],
        }

        vista_records, oracle_records = generate_facility_scenario(
            vha_id, check_date, seed=hash(vha_id) % 10000
        )

        vista_dicts = [r.to_api_dict() for r in vista_records]
        oracle_dicts = [r.to_api_dict() for r in oracle_records]
        mapping_reports = run_mapping_validation(vista_dicts, oracle_dicts)
        facility_result["mapping_validation"] = [r.to_dict() for r in mapping_reports]

        recon_results = run_reconciliation(
            vista_records, oracle_records, status.facility.name
        )
        facility_result["reconciliation"] = [r.to_dict() for r in recon_results]

        all_results["facilities"].append(facility_result)

    print_header("OVERALL ASSESSMENT COMPLETE")
    total_facilities = len(all_results["facilities"])
    total_duplicates = sum(
        len(f["reconciliation"]) for f in all_results["facilities"]
    )
    critical_count = sum(
        1
        for f in all_results["facilities"]
        for r in f["reconciliation"]
        if r["recommendation"]["priority"] == 1
    )
    print(f"  Facilities assessed: {total_facilities}")
    print(f"  Total duplicate pairs found: {total_duplicates}")
    print(f"  Critical (pharmacist review needed): {critical_count}")
    print(f"  Assessment date: {check_date.isoformat()}")

    dup_risk_facilities = get_facilities_in_duplicate_risk(check_date)
    if dup_risk_facilities:
        print(f"\n  Facilities currently in duplicate-risk window:")
        for f in dup_risk_facilities:
            print(f"    - {f.name} ({f.vha_id})")

    if output_json:
        print_header("JSON OUTPUT")
        print(json.dumps(all_results, indent=2))

    return all_results


def main() -> None:
    parser = argparse.ArgumentParser(
        description="EHR Data Mapping Validation & Cross-System Prescription Reconciliation Tool",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  %(prog)s --round 1 --date 2026-04-13
  %(prog)s --facility VHA_553 --date 2026-04-15
  %(prog)s --round 1 --round 2 --date 2026-06-08 --json
        """,
    )
    parser.add_argument(
        "--facility",
        type=str,
        action="append",
        help="Target facility VHA_ID (e.g., VHA_553). Can be specified multiple times.",
    )
    parser.add_argument(
        "--round",
        type=int,
        action="append",
        choices=[1, 2, 3, 4],
        help="Target transition round (1-4). Can be specified multiple times.",
    )
    parser.add_argument(
        "--date",
        type=str,
        default=None,
        help="Assessment date in YYYY-MM-DD format (default: today).",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        default=False,
        help="Output full results as JSON.",
    )

    args = parser.parse_args()

    if args.date:
        try:
            check_date = date.fromisoformat(args.date)
        except ValueError:
            print(f"Error: Invalid date format '{args.date}'. Use YYYY-MM-DD.", file=sys.stderr)
            sys.exit(1)
    else:
        check_date = date.today()

    target_vha_ids: list[str] = []

    if args.facility:
        target_vha_ids.extend(args.facility)

    if args.round:
        for round_num in args.round:
            round_enum = TransitionRound(round_num)
            facilities = get_facilities_by_round(round_enum)
            target_vha_ids.extend(f.vha_id for f in facilities)

    if not target_vha_ids:
        target_vha_ids = [f.vha_id for f in FACILITIES]

    target_vha_ids = list(dict.fromkeys(target_vha_ids))

    print(SEPARATOR)
    print("  EHR DATA MAPPING VALIDATION & PRESCRIPTION RECONCILIATION TOOL")
    print("  VA VistA-to-Oracle Health EHR Transition 2026")
    print(f"  Assessment Date: {check_date.isoformat()}")
    print(f"  Target Facilities: {len(target_vha_ids)}")
    print(SEPARATOR)

    run_full_assessment(target_vha_ids, check_date, output_json=args.json)


if __name__ == "__main__":
    main()
