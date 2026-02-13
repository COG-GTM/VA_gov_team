"""
EHR data mapping validation between VistA and Oracle Health medication records.

Validates field mappings using the documented API-to-EHR map, checks data type
consistency, and flags missing or unmapped fields across the two systems.
"""

from dataclasses import dataclass
from enum import Enum
from typing import Any, Optional


class DataSource(Enum):
    VISTA = "vista"
    ORACLE_HEALTH = "oracle_health"
    SCDF_COMBINED = "scdf_combined"


class FieldStatus(Enum):
    MAPPED = "mapped"
    UNMAPPED = "unmapped"
    MISSING = "missing"
    TYPE_MISMATCH = "type_mismatch"
    VALUE_MISMATCH = "value_mismatch"


@dataclass(frozen=True)
class FieldMapping:
    api_field: str
    mhv_field: str
    vista_label: str
    oracle_health_resource: str
    data_type: str
    required: bool

    def to_dict(self) -> dict:
        return {
            "api_field": self.api_field,
            "mhv_field": self.mhv_field,
            "vista_label": self.vista_label,
            "oracle_health_resource": self.oracle_health_resource,
            "data_type": self.data_type,
            "required": self.required,
        }


MEDICATION_FIELD_MAPPINGS: list[FieldMapping] = [
    FieldMapping(
        api_field="prescriptionName",
        mhv_field="drugName",
        vista_label="Drug Name",
        oracle_health_resource="(MD) medicationCodeableConcept.coding.%Get(0).display",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="prescriptionId",
        mhv_field="id",
        vista_label="IEN",
        oracle_health_resource="(MD) medicationCodeableConcept.coding[0].code",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="prescriptionNumber",
        mhv_field="prescriptionNumber",
        vista_label="Prescription Number",
        oracle_health_resource="(MR) id",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="orderedDate",
        mhv_field="issueDate",
        vista_label="Issue Date/Time",
        oracle_health_resource="(MR) authoredOn",
        data_type="date",
        required=True,
    ),
    FieldMapping(
        api_field="sortedDispensedDate",
        mhv_field="sortedDispenseDate",
        vista_label="Release Date/Time",
        oracle_health_resource="(MD) whenPrepared",
        data_type="date",
        required=False,
    ),
    FieldMapping(
        api_field="dispStatus",
        mhv_field="dispStatus",
        vista_label="Status",
        oracle_health_resource="(MD) status",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="refillRemaining",
        mhv_field="refillsRemaining",
        vista_label="Refills Remaining",
        oracle_health_resource="(MR) dispenseRequest.numberOfRepeatsAllowed",
        data_type="number",
        required=True,
    ),
    FieldMapping(
        api_field="expirationDate",
        mhv_field="expirationCancelDate",
        vista_label="Expiration Date",
        oracle_health_resource="(MR) dispenseRequest.validityPeriod.end",
        data_type="date",
        required=True,
    ),
    FieldMapping(
        api_field="facilityName",
        mhv_field="divisionName",
        vista_label="Facility Name",
        oracle_health_resource="(MD) location.reference",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="sig",
        mhv_field="instructions",
        vista_label="SIG",
        oracle_health_resource="(MD) dosageInstruction.%Get(0).text",
        data_type="string",
        required=True,
    ),
    FieldMapping(
        api_field="indicationForUse",
        mhv_field="reason",
        vista_label="Reason",
        oracle_health_resource="(MR) reasonCode.%Get(0).coding.%Get(0).display",
        data_type="string",
        required=False,
    ),
    FieldMapping(
        api_field="quantity",
        mhv_field="quantity",
        vista_label="Quantity",
        oracle_health_resource="(MD) quantity.value",
        data_type="number",
        required=True,
    ),
    FieldMapping(
        api_field="providerFirstName",
        mhv_field="providerFirstName",
        vista_label="Provider",
        oracle_health_resource='(MR) $p(requester.display, ", ", 1)',
        data_type="string",
        required=False,
    ),
    FieldMapping(
        api_field="providerLastName",
        mhv_field="providerLastName",
        vista_label="Provider",
        oracle_health_resource='(MR) $p(requester.display, ", ", 2)',
        data_type="string",
        required=False,
    ),
]


@dataclass
class FieldValidationResult:
    field_name: str
    status: FieldStatus
    vista_value: Optional[Any] = None
    oracle_value: Optional[Any] = None
    expected_type: str = ""
    message: str = ""

    def to_dict(self) -> dict:
        result: dict[str, Any] = {
            "field_name": self.field_name,
            "status": self.status.value,
            "message": self.message,
        }
        if self.vista_value is not None:
            result["vista_value"] = str(self.vista_value)
        if self.oracle_value is not None:
            result["oracle_value"] = str(self.oracle_value)
        if self.expected_type:
            result["expected_type"] = self.expected_type
        return result


@dataclass
class MappingValidationReport:
    total_fields: int
    mapped_count: int
    unmapped_count: int
    missing_count: int
    type_mismatch_count: int
    value_mismatch_count: int
    field_results: list[FieldValidationResult]

    @property
    def is_valid(self) -> bool:
        return self.missing_count == 0 and self.type_mismatch_count == 0

    @property
    def coverage_pct(self) -> float:
        if self.total_fields == 0:
            return 0.0
        return (self.mapped_count / self.total_fields) * 100

    def to_dict(self) -> dict:
        return {
            "total_fields": self.total_fields,
            "mapped_count": self.mapped_count,
            "unmapped_count": self.unmapped_count,
            "missing_count": self.missing_count,
            "type_mismatch_count": self.type_mismatch_count,
            "value_mismatch_count": self.value_mismatch_count,
            "coverage_pct": round(self.coverage_pct, 1),
            "is_valid": self.is_valid,
            "field_results": [r.to_dict() for r in self.field_results],
        }


TYPE_VALIDATORS: dict[str, type] = {
    "string": str,
    "number": (int, float),
    "date": str,
    "boolean": bool,
}


def _check_type(value: Any, expected_type: str) -> bool:
    if value is None:
        return True
    validator = TYPE_VALIDATORS.get(expected_type)
    if validator is None:
        return True
    return isinstance(value, validator)


def _normalize_drug_name(name: str) -> str:
    return name.strip().upper().replace("  ", " ")


def _normalize_date(date_val: str) -> str:
    if not date_val:
        return ""
    return date_val[:10]


def validate_medication_mapping(
    vista_record: dict[str, Any],
    oracle_record: dict[str, Any],
) -> MappingValidationReport:
    results: list[FieldValidationResult] = []
    mapped = 0
    unmapped = 0
    missing = 0
    type_mismatches = 0
    value_mismatches = 0

    for mapping in MEDICATION_FIELD_MAPPINGS:
        field_name = mapping.api_field
        vista_val = vista_record.get(field_name)
        oracle_val = oracle_record.get(field_name)

        if vista_val is None and oracle_val is None:
            if mapping.required:
                missing += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.MISSING,
                    expected_type=mapping.data_type,
                    message=f"Required field '{field_name}' missing from both VistA and Oracle Health records.",
                ))
            else:
                unmapped += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.UNMAPPED,
                    expected_type=mapping.data_type,
                    message=f"Optional field '{field_name}' not present in either record.",
                ))
            continue

        if not _check_type(vista_val, mapping.data_type) or not _check_type(oracle_val, mapping.data_type):
            type_mismatches += 1
            results.append(FieldValidationResult(
                field_name=field_name,
                status=FieldStatus.TYPE_MISMATCH,
                vista_value=vista_val,
                oracle_value=oracle_val,
                expected_type=mapping.data_type,
                message=f"Type mismatch for '{field_name}': expected {mapping.data_type}.",
            ))
            continue

        if vista_val is not None and oracle_val is not None:
            values_match = False
            if mapping.data_type == "string":
                if field_name == "prescriptionName":
                    values_match = _normalize_drug_name(str(vista_val)) == _normalize_drug_name(str(oracle_val))
                else:
                    values_match = str(vista_val).strip() == str(oracle_val).strip()
            elif mapping.data_type == "date":
                values_match = _normalize_date(str(vista_val)) == _normalize_date(str(oracle_val))
            else:
                values_match = vista_val == oracle_val

            if values_match:
                mapped += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.MAPPED,
                    vista_value=vista_val,
                    oracle_value=oracle_val,
                    message=f"Field '{field_name}' mapped successfully between VistA and Oracle Health.",
                ))
            else:
                value_mismatches += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.VALUE_MISMATCH,
                    vista_value=vista_val,
                    oracle_value=oracle_val,
                    message=f"Value mismatch for '{field_name}': VistA='{vista_val}' vs Oracle='{oracle_val}'.",
                ))
        else:
            source = "VistA" if vista_val is not None else "Oracle Health"
            other = "Oracle Health" if vista_val is not None else "VistA"
            if mapping.required:
                missing += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.MISSING,
                    vista_value=vista_val,
                    oracle_value=oracle_val,
                    expected_type=mapping.data_type,
                    message=f"Required field '{field_name}' present in {source} but missing from {other}.",
                ))
            else:
                mapped += 1
                results.append(FieldValidationResult(
                    field_name=field_name,
                    status=FieldStatus.MAPPED,
                    vista_value=vista_val,
                    oracle_value=oracle_val,
                    message=f"Optional field '{field_name}' only in {source}; acceptable for non-required field.",
                ))

    return MappingValidationReport(
        total_fields=len(MEDICATION_FIELD_MAPPINGS),
        mapped_count=mapped,
        unmapped_count=unmapped,
        missing_count=missing,
        type_mismatch_count=type_mismatches,
        value_mismatch_count=value_mismatches,
        field_results=results,
    )


def get_mapping_for_field(api_field: str) -> Optional[FieldMapping]:
    for mapping in MEDICATION_FIELD_MAPPINGS:
        if mapping.api_field == api_field:
            return mapping
    return None
