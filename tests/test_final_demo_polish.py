"""Regression checks for the final demo-readiness polish."""

from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def _source(relative_path: str) -> str:
    return (ROOT / relative_path).read_text(encoding="utf-8")


def test_evidence_dashboard_uses_active_dataset_counts_and_verified_rate():
    source = _source("ui/views/evidence_view.py")

    assert "len(suppliers)} supplier records in the active database" in source
    assert "100% Live Crustdata" not in source
    assert "View Complete {total_supp}-Supplier Coverage Matrix" in source
    assert "verified_slots = sum(" in source
    assert "Historical Crustdata Search Record" in source
    assert "Live Crustdata API Provenance Trail" not in source


def test_rfq_preparation_falls_back_to_individual_candidates_without_populated_shortlist():
    source = _source("ui/views/rfq_view.py")

    assert "usable_shortlists = [sl for sl in shortlists if sl.items]" in source
    assert "prep_options = [shortlist_option, individual_option] if usable_shortlists else [individual_option]" in source
    assert "No populated shortlist is available for this brief." in source
    assert 'if prep_source == shortlist_option:' in source


def test_evaluation_labels_profile_completeness_separately_from_evidence():
    source = _source("ui/views/evaluation_view.py")

    assert 'st.metric("Profile Completeness"' in source
    assert "separate from " in source
    assert "Evidence & Trust completeness" in source
