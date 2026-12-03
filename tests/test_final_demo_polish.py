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


def test_seed_demo_enforces_mandatory_otr_limit_on_scenario(tmp_path, monkeypatch):
    """Verify seeded demo brief enforces OTR <= 1.0 cc/m2/day against quotation_scenario.csv cases."""
    import sys
    from core.models import (
        Incoterm,
        QuotationCommercialData,
        QuotationStatus,
        QuotationTechnicalCompliance,
        SupplierQuotation,
    )
    from db.repository import VendorIQRepository
    from services.quotation_comparison import TechnicalComplianceEvaluator
    import scripts.seed_demo as seed_demo

    demo_db = tmp_path / "demo_seed_verify.sqlite"
    monkeypatch.setattr(sys, "argv", ["seed_demo.py", "--db", str(demo_db)])
    assert seed_demo.main() == 0

    repo = VendorIQRepository(db_path=str(demo_db))
    brief = repo.get_brief("BRIEF-SYNTHETIC-PACKAGING-01")
    assert brief is not None
    assert "OTR <= 1.0" in brief.description

    def _make_quote(qid: str, supp_id: str, company: str, price: float, curr: str, otr: str) -> SupplierQuotation:
        return SupplierQuotation(
            quotation_id=qid,
            rfq_id=f"RFQ-{supp_id}",
            supplier_id=supp_id,
            brief_id=brief.brief_id,
            company_name=company,
            version=1,
            status=QuotationStatus.UNDER_REVIEW,
            commercial=QuotationCommercialData(
                quoted_currency=curr,
                quoted_unit_price=price,
                quoted_quantity=50000,
                min_order_quantity=10000,
                lead_time_weeks=4,
                payment_terms="Net 30",
                incoterms=Incoterm.FOB,
            ),
            compliance=QuotationTechnicalCompliance(
                product_category="Flexible Packaging",
                structure_description="12u PET / 15u Met-BOPP / 50u PE",
                thickness_microns=77.0,
                otr_value=otr,
                wvtr_value="0.6",
                test_standards_cited=["ASTM D3985", "ASTM F1249"],
                has_tds_document=False,
                mandatory_requirements_met=False,
            ),
        )

    alpha_ok, _, _, _ = TechnicalComplianceEvaluator.evaluate_compliance(
        _make_quote("Q-A", "DEMO-SYNTH-ALPHA", "Alpha Barrier Films (Synthetic)", 1.52, "USD", "0.8"),
        brief,
    )
    beta_ok, beta_failures, _, _ = TechnicalComplianceEvaluator.evaluate_compliance(
        _make_quote("Q-B", "DEMO-SYNTH-BETA", "Beta Green Packaging (Synthetic)", 1.28, "USD", "1.6"),
        brief,
    )
    gamma_ok, _, _, _ = TechnicalComplianceEvaluator.evaluate_compliance(
        _make_quote("Q-G", "DEMO-SYNTH-GAMMA", "Gamma Flexible Films (Synthetic)", 139.0, "INR", "0.9"),
        brief,
    )

    assert alpha_ok is True
    assert beta_ok is False
    assert any("OTR" in reason for reason in beta_failures)
    assert gamma_ok is True
