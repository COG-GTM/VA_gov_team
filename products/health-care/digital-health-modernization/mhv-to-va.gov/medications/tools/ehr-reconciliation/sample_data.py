"""
Sample data generator for the EHR reconciliation tool.

Generates realistic VistA and Oracle Health medication records that simulate
the duplicate and mismatch scenarios expected during the 2026 facility cutovers.
"""

import random
from datetime import date, timedelta

from .field_mapping import DataSource
from .reconciliation import MedicationRecord


SAMPLE_MEDICATIONS = [
    {
        "name": "METFORMIN HCL 500MG TAB",
        "ndc": "00093107201",
        "sig": "TAKE 1 TABLET BY MOUTH TWICE DAILY WITH MEALS",
        "quantity": 60,
        "indication": "Type 2 Diabetes Mellitus",
    },
    {
        "name": "LISINOPRIL 10MG TAB",
        "ndc": "00093505601",
        "sig": "TAKE 1 TABLET BY MOUTH DAILY",
        "quantity": 30,
        "indication": "Hypertension",
    },
    {
        "name": "ATORVASTATIN CALCIUM 40MG TAB",
        "ndc": "00071015723",
        "sig": "TAKE 1 TABLET BY MOUTH AT BEDTIME",
        "quantity": 30,
        "indication": "Hyperlipidemia",
    },
    {
        "name": "AMLODIPINE BESYLATE 5MG TAB",
        "ndc": "00069154030",
        "sig": "TAKE 1 TABLET BY MOUTH DAILY",
        "quantity": 30,
        "indication": "Hypertension",
    },
    {
        "name": "OMEPRAZOLE 20MG CAP",
        "ndc": "00186067031",
        "sig": "TAKE 1 CAPSULE BY MOUTH DAILY BEFORE BREAKFAST",
        "quantity": 30,
        "indication": "Gastroesophageal Reflux Disease",
    },
    {
        "name": "SERTRALINE HCL 50MG TAB",
        "ndc": "00093041801",
        "sig": "TAKE 1 TABLET BY MOUTH DAILY",
        "quantity": 30,
        "indication": "Major Depressive Disorder",
    },
    {
        "name": "GABAPENTIN 300MG CAP",
        "ndc": "00228262611",
        "sig": "TAKE 1 CAPSULE BY MOUTH THREE TIMES DAILY",
        "quantity": 90,
        "indication": "Neuropathic Pain",
    },
    {
        "name": "TAMSULOSIN HCL 0.4MG CAP",
        "ndc": "00597003201",
        "sig": "TAKE 1 CAPSULE BY MOUTH DAILY 30 MINUTES AFTER MEAL",
        "quantity": 30,
        "indication": "Benign Prostatic Hyperplasia",
    },
    {
        "name": "ALBUTEROL SUL 2.5MG/3ML INH SOL",
        "ndc": "00487950125",
        "sig": "INHALE 1 VIAL BY NEBULIZER EVERY 4-6 HOURS AS NEEDED",
        "quantity": 75,
        "indication": "Asthma",
    },
    {
        "name": "WARFARIN SODIUM 5MG TAB",
        "ndc": "00056017275",
        "sig": "TAKE 1 TABLET BY MOUTH DAILY AS DIRECTED",
        "quantity": 30,
        "indication": "Atrial Fibrillation / Anticoagulation",
    },
]

SAMPLE_PROVIDERS = [
    ("JOHN", "SMITH"),
    ("SARAH", "JOHNSON"),
    ("MICHAEL", "WILLIAMS"),
    ("JENNIFER", "BROWN"),
    ("DAVID", "JONES"),
]

FACILITY_DETAILS = {
    "VHA_553": "VA Detroit Healthcare System",
    "VHA_655": "VA Saginaw Healthcare System",
    "VHA_506": "VA Ann Arbor Healthcare System",
    "VHA_515": "VA Battle Creek Medical Center",
    "VHA_552": "Dayton VA Medical Center",
    "VHA_538": "Chillicothe VA Medical Center",
    "VHA_539": "Cincinnati VA Medical Center",
    "VHA_583": "Richard L. Roudebush VA Medical Center",
    "VHA_610": "Marion VA Medical Center",
    "VHA_541": "Louis Stokes Cleveland VA Medical Center",
    "VHA_463": "VA Alaska Healthcare System",
}


def _generate_vista_rx_number(seed: int) -> str:
    return f"{2700000 + seed}A"


def _generate_oracle_rx_number(seed: int) -> str:
    return f"OH-{100000 + seed}"


def generate_cutover_duplicate_pair(
    facility_vha_id: str,
    med_index: int,
    base_date: date,
    scenario: str = "transferred",
) -> tuple[MedicationRecord, MedicationRecord]:
    med = SAMPLE_MEDICATIONS[med_index % len(SAMPLE_MEDICATIONS)]
    provider = SAMPLE_PROVIDERS[med_index % len(SAMPLE_PROVIDERS)]
    facility_name = FACILITY_DETAILS.get(facility_vha_id, "Unknown VA Facility")

    ordered = base_date - timedelta(days=random.randint(30, 180))
    dispensed = ordered + timedelta(days=random.randint(1, 14))
    expiration = ordered + timedelta(days=365)

    vista_record = MedicationRecord(
        record_id=f"vista-{facility_vha_id}-{med_index:04d}",
        source=DataSource.VISTA,
        prescription_name=med["name"],
        prescription_number=_generate_vista_rx_number(med_index * 100 + hash(facility_vha_id) % 100),
        ndc=med["ndc"],
        ordered_date=ordered.isoformat(),
        dispensed_date=dispensed.isoformat(),
        status="Active" if scenario != "stale_vista" else "Expired",
        refills_remaining=3 if scenario != "stale_vista" else 0,
        expiration_date=expiration.isoformat() if scenario != "stale_vista" else (base_date - timedelta(days=10)).isoformat(),
        facility_name=facility_name,
        facility_vha_id=facility_vha_id,
        sig=med["sig"],
        quantity=med["quantity"],
        provider_first_name=provider[0],
        provider_last_name=provider[1],
        indication_for_use=med["indication"],
        prescription_source="RX",
        category="Rx Medication",
    )

    oracle_name = med["name"]
    oracle_sig = med["sig"]
    oracle_provider = provider
    oracle_ndc = med["ndc"]

    if scenario == "rx_number_change":
        pass
    elif scenario == "concurrent_active":
        oracle_sig = med["sig"].replace("DAILY", "ONCE DAILY")
    elif scenario == "partial_match":
        oracle_name = oracle_name.split(" ")[0] + " " + oracle_name.split(" ")[1] + " TABLET"
        oracle_ndc = ""
        oracle_provider = SAMPLE_PROVIDERS[(med_index + 1) % len(SAMPLE_PROVIDERS)]
    elif scenario == "stale_vista":
        pass

    oracle_record = MedicationRecord(
        record_id=f"oracle-{facility_vha_id}-{med_index:04d}",
        source=DataSource.ORACLE_HEALTH,
        prescription_name=oracle_name,
        prescription_number=_generate_oracle_rx_number(med_index * 100 + hash(facility_vha_id) % 100),
        ndc=oracle_ndc,
        ordered_date=ordered.isoformat() if scenario != "partial_match" else (ordered + timedelta(days=2)).isoformat(),
        dispensed_date=dispensed.isoformat(),
        status="Active",
        refills_remaining=3,
        expiration_date=expiration.isoformat(),
        facility_name=facility_name,
        facility_vha_id=facility_vha_id,
        sig=oracle_sig,
        quantity=med["quantity"],
        provider_first_name=oracle_provider[0],
        provider_last_name=oracle_provider[1],
        indication_for_use=med["indication"],
        prescription_source="RX",
        category="VA Prescription",
    )

    return vista_record, oracle_record


def generate_unique_medication(
    source: DataSource,
    facility_vha_id: str,
    med_index: int,
    base_date: date,
) -> MedicationRecord:
    med = SAMPLE_MEDICATIONS[med_index % len(SAMPLE_MEDICATIONS)]
    provider = SAMPLE_PROVIDERS[med_index % len(SAMPLE_PROVIDERS)]
    facility_name = FACILITY_DETAILS.get(facility_vha_id, "Unknown VA Facility")
    ordered = base_date - timedelta(days=random.randint(30, 180))
    dispensed = ordered + timedelta(days=random.randint(1, 14))
    expiration = ordered + timedelta(days=365)

    if source == DataSource.VISTA:
        rx_num = _generate_vista_rx_number(med_index * 200 + hash(facility_vha_id) % 100)
        rec_id = f"vista-unique-{facility_vha_id}-{med_index:04d}"
    else:
        rx_num = _generate_oracle_rx_number(med_index * 200 + hash(facility_vha_id) % 100)
        rec_id = f"oracle-unique-{facility_vha_id}-{med_index:04d}"

    return MedicationRecord(
        record_id=rec_id,
        source=source,
        prescription_name=med["name"],
        prescription_number=rx_num,
        ndc=med["ndc"],
        ordered_date=ordered.isoformat(),
        dispensed_date=dispensed.isoformat(),
        status="Active",
        refills_remaining=random.randint(0, 5),
        expiration_date=expiration.isoformat(),
        facility_name=facility_name,
        facility_vha_id=facility_vha_id,
        sig=med["sig"],
        quantity=med["quantity"],
        provider_first_name=provider[0],
        provider_last_name=provider[1],
        indication_for_use=med["indication"],
        prescription_source="RX",
        category="Rx Medication" if source == DataSource.VISTA else "VA Prescription",
    )


def generate_facility_scenario(
    facility_vha_id: str,
    base_date: date,
    seed: int = 42,
) -> tuple[list[MedicationRecord], list[MedicationRecord]]:
    random.seed(seed)

    vista_records: list[MedicationRecord] = []
    oracle_records: list[MedicationRecord] = []

    scenarios = [
        "transferred",
        "concurrent_active",
        "rx_number_change",
        "stale_vista",
        "partial_match",
        "transferred",
    ]

    for i, scenario in enumerate(scenarios):
        vista_rec, oracle_rec = generate_cutover_duplicate_pair(
            facility_vha_id, i, base_date, scenario
        )
        vista_records.append(vista_rec)
        oracle_records.append(oracle_rec)

    for i in range(2):
        vista_records.append(generate_unique_medication(
            DataSource.VISTA, facility_vha_id, len(scenarios) + i, base_date
        ))

    for i in range(2):
        oracle_records.append(generate_unique_medication(
            DataSource.ORACLE_HEALTH, facility_vha_id, len(scenarios) + 2 + i, base_date
        ))

    return vista_records, oracle_records
