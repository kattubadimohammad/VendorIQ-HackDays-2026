"""Regression tests for evidence population versus verification checklist semantics."""

from services.evidence_service import SupplierEvidenceService
from core.models import EvidenceCategory, EvidenceStatus, SupplierEvidenceRecord


def test_populated_claims_are_not_mistaken_for_verified_evidence():
    service = SupplierEvidenceService(repository=object())
    statuses = [
        EvidenceStatus.SELF_REPORTED,
        EvidenceStatus.UNVERIFIED,
        EvidenceStatus.MISSING,
        EvidenceStatus.SELF_REPORTED,
        EvidenceStatus.UNVERIFIED,
        EvidenceStatus.MISSING,
        EvidenceStatus.MISSING,
    ]
    records = [
        SupplierEvidenceRecord(
            supplier_id="SUPP-TEST-01",
            category=category,
            claim=f"Test claim for {category.value}",
            status=status,
            source_name="Company Directory Overview" if status != EvidenceStatus.MISSING else "Missing Data Assessment",
        )
        for category, status in zip(EvidenceCategory, statuses)
    ]

    kpis = service.calculate_evidence_completeness(records)
    checklist = service.get_missing_evidence_checklist(records)

    assert kpis["completeness_percentage"] == 57.1
    assert kpis["verified_count"] == 0
    assert kpis["self_reported_count"] == 2
    assert kpis["unverified_count"] == 2
    assert kpis["missing_count"] == 3
    assert len(checklist) == 7
    assert {item["status"] for item in checklist} == {
        "SELF_REPORTED",
        "UNVERIFIED",
        "MISSING",
    }
