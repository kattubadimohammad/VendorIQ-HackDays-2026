"""
Phase 1 Regression Tests: Truth-in-Evidence Boundaries.

Verifies:
1. Supplier-declared TDS or PDF/XLSX text is never labeled EvidenceStatus.VERIFIED.
2. Supplier statements that a TDS or independent laboratory report is attached do not
   automatically establish human-reviewed authenticity or unblock barrier contract awards.
3. Document presence, supplier declaration, human review, and independent verification
   are cleanly separated across models, extraction, and comparison rows.
4. Comparison display helper never renders "VERIFIED (TDS)" based solely on has_tds_document=True.
5. Existing Alpha/Gamma barrier award blocking and Beta's OTR disqualification remain intact.
"""

from pathlib import Path
import inspect
import pytest

from cloud_demo import ensure_cloud_demo_database
from core.exceptions import DataValidationError
from core.models import (
    ComparisonRecommendationType,
    EvidenceCategory,
    EvidenceStatus,
    Incoterm,
    QuotationCommercialData,
    QuotationComparisonRow,
    QuotationStatus,
    QuotationTechnicalCompliance,
    SourcingBrief,
    SourcingCriteria,
    SupplierProfile,
    SupplierQuotation,
)
from db.repository import VendorIQRepository
from services.quotation_extractor import QuotationDataExtractor
from services.quotation_service import QuotationService
from tests.test_quotations_12b import make_synthetic_pdf, make_synthetic_xlsx
from ui.data_service import DashboardDataService
from ui.views.quotation_view import format_comparison_evidence_tier


class TestSupplierDeclarationVsVerification:
    """Extracted PDF/XLSX wording must never promote supplier claims to verified or human-reviewed."""

    def test_pdf_tds_and_lab_statements_remain_unverified_declarations(self):
        pdf_bytes = make_synthetic_pdf([
            "OFFICIAL SUPPLIER QUOTATION",
            "Structure: 12u PET / 15u EVOH / 50u PE High Barrier",
            "Total Thickness: 77 microns",
            "OTR: 0.8 cc/m2/day at 23C (ASTM D3985)",
            "WVTR: 0.4 g/m2/day at 38C (ASTM F1249)",
            "Technical Data Sheet: Attached",
            "Independent accredited laboratory OTR/WVTR test report: Attached",
            "Certifications: ISO 9001:2015, BRCGS",
            "Unit Price: $1.40 USD",
            "Quoted Quantity: 50,000 units",
            "Minimum Order Quantity: 10,000 units",
            "Production Lead Time: 4 weeks",
            "Payment Terms: Net 30 days",
            "Incoterms: DDP Buyer Warehouse",
        ])

        draft = QuotationDataExtractor().extract_from_file(pdf_bytes, "Claimed_Docs_Quote.pdf")
        comp = draft.compliance

        # Supplier declaration captured separately
        assert comp.supplier_declared_tds_available is True
        assert comp.supplier_declared_lab_report_available is True

        # Never automatically establishes human-reviewed document authenticity or verification
        assert comp.has_tds_document is False
        assert comp.has_independent_lab_report is False
        assert comp.tds_human_reviewed is False
        assert comp.lab_report_human_reviewed is False
        assert comp.independently_verified is False
        assert comp.mandatory_requirements_met is False

        # Never marked EvidenceStatus.VERIFIED
        assert comp.evidence_status_map[EvidenceCategory.BARRIER_FILM_EXPERIENCE.value] == EvidenceStatus.SELF_REPORTED
        assert comp.evidence_status_map[EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS.value] == EvidenceStatus.SELF_REPORTED

    def test_xlsx_tds_and_lab_statements_remain_unverified_declarations(self):
        xlsx_bytes = make_synthetic_xlsx({
            "A1": "SUPPLIER QUOTATION SHEET",
            "A2": "Unit Price (USD)", "B2": "1.38",
            "A3": "Order Quantity", "B3": "50000",
            "A4": "Lead Time Weeks", "B4": "4",
            "A5": "Incoterms", "B5": "FOB",
            "A6": "Payment Terms", "B6": "Net 30",
            "A7": "Structure", "B7": "PET / EVOH / PE Barrier Film",
            "A8": "OTR", "B8": "0.9 cc/m2/day",
            "A9": "Documentation", "B9": "Technical Data Sheet attached and third-party laboratory test report attached",
        })

        draft = QuotationDataExtractor().extract_from_file(xlsx_bytes, "Claimed_Docs_Quote.xlsx")
        comp = draft.compliance

        assert comp.supplier_declared_tds_available is True
        assert comp.supplier_declared_lab_report_available is True
        assert comp.has_tds_document is False
        assert comp.has_independent_lab_report is False
        assert comp.tds_human_reviewed is False
        assert comp.lab_report_human_reviewed is False
        assert comp.independently_verified is False
        assert comp.evidence_status_map[EvidenceCategory.BARRIER_FILM_EXPERIENCE.value] != EvidenceStatus.VERIFIED

    def test_award_blocked_when_pdf_merely_claims_tds_and_lab_attached(self, tmp_path):
        db_path = str(tmp_path / "phase1_award_block.sqlite")
        repo = VendorIQRepository(db_path=db_path)
        repo.initialize()
        service = QuotationService(repository=repo)
        service.base_dir = str(tmp_path)

        supplier = SupplierProfile(
            supplier_id="SUPP-CLAIM-01",
            company_name="Claimant Barrier Packaging Ltd",
            domain="claimant-barrier.example",
            headquarters_country="India",
        )
        repo.create_supplier(supplier)

        brief = SourcingBrief(
            brief_id="BRIEF-PHASE1-01",
            title="High Barrier Flexible Packaging",
            buyer_organization="Synthetic Packaging Buyer",
            description="Mandatory OTR < 1.0 cc/m2/day and WVTR < 0.5 g/m2/day.",
            criteria=SourcingCriteria(
                product_description="High Barrier Flexible Packaging",
                target_industries=["Flexible Packaging"],
                target_geographies=["India"],
            ),
        )
        repo.create_brief(brief)

        pdf_bytes = make_synthetic_pdf([
            "QUOTATION",
            "Structure: 12u PET / 15u EVOH / 50u PE",
            "OTR: 0.7 cc/m2/day (ASTM D3985)",
            "WVTR: 0.4 g/m2/day (ASTM F1249)",
            "Technical Data Sheet: Attached",
            "Independent accredited laboratory OTR/WVTR test report: Attached",
            "Unit Price: $1.35 USD",
            "Quoted Quantity: 50,000 units",
            "Minimum Order Quantity: 10,000 units",
            "Production Lead Time: 4 weeks",
            "Payment Terms: Net 30 days",
            "Incoterms: DDP Warehouse",
        ])

        dash = DashboardDataService(repository=repo)
        dash.get_quotation_service().base_dir = str(tmp_path)
        rfq = dash.create_and_persist_supplier_rfq(
            brief=brief,
            supplier=supplier,
            contact_person="Buyer Audit",
        )
        rfq_id = rfq.rfq_id

        quote = dash.get_quotation_service().ingest_quotation_file(
            rfq_id=rfq_id,
            filename="Claimed_Only.pdf",
            content_bytes=pdf_bytes,
            user_name="Buyer Audit",
            brief_id=brief.brief_id,
            supplier_id=supplier.supplier_id,
            company_name=supplier.company_name,
        )

        # Buyer confirms commercial terms only, without reviewing documents
        confirmed = dash.get_quotation_service().confirm_and_validate_quotation(
            quotation_id=quote.quotation_id,
            user_name="Buyer Audit",
            confirmed_commercial=quote.commercial,
            notes="Commercial fields confirmed only; TDS and lab report still pending inspection.",
        )
        assert confirmed.compliance.supplier_declared_tds_available is True
        assert confirmed.compliance.supplier_declared_lab_report_available is True
        assert confirmed.compliance.has_tds_document is False
        assert confirmed.compliance.has_independent_lab_report is False
        assert confirmed.compliance.independently_verified is False

        with pytest.raises(DataValidationError, match="Technical Data Sheet"):
            dash.get_quotation_service().accept_quotation_for_award(
                quotation_id=quote.quotation_id,
                user_name="Buyer Audit",
                award_notes="Must stay blocked until authentic TDS and lab report are actually reviewed.",
            )


class TestComparisonDisplaySeparation:
    """Comparison screen must never render VERIFIED (TDS) from has_tds_document=True alone."""

    def _make_row(self, **overrides) -> QuotationComparisonRow:
        defaults = dict(
            quotation_id="Q-1",
            rfq_id="RFQ-1",
            supplier_id="SUPP-1",
            company_name="Example Packaging Ltd",
            version=1,
            status=QuotationStatus.UNDER_REVIEW,
            quoted_currency="USD",
            quoted_unit_price=1.40,
            incoterms=Incoterm.DDP,
        )
        defaults.update(overrides)
        return QuotationComparisonRow(**defaults)

    def test_has_tds_document_alone_never_renders_verified_tds(self):
        row_tds_only = self._make_row(has_tds_document=True, tds_human_reviewed=True)
        label_tds_only = format_comparison_evidence_tier(row_tds_only)
        assert "VERIFIED (TDS)" not in label_tds_only
        assert "UNVERIFIED" in label_tds_only
        assert "TDS" in label_tds_only

        row_tds_and_lab = self._make_row(
            has_tds_document=True,
            has_independent_lab_report=True,
            tds_human_reviewed=True,
            lab_report_human_reviewed=True,
            independently_verified=False,
        )
        label_reviewed = format_comparison_evidence_tier(row_tds_and_lab)
        assert "VERIFIED (TDS)" not in label_reviewed
        assert "UNVERIFIED" in label_reviewed

    def test_supplier_declaration_vs_self_reported_vs_verified(self):
        row_declared = self._make_row(supplier_declared_tds_available=True)
        assert "SUPPLIER-DECLARED" in format_comparison_evidence_tier(row_declared)
        assert "UNVERIFIED" in format_comparison_evidence_tier(row_declared)

        row_plain = self._make_row()
        assert format_comparison_evidence_tier(row_plain) == "SELF-REPORTED"

        row_verified = self._make_row(
            has_tds_document=True,
            has_independent_lab_report=True,
            independently_verified=True,
        )
        assert format_comparison_evidence_tier(row_verified) == "INDEPENDENTLY VERIFIED"

    def test_quotation_view_source_has_no_verified_tds_label(self):
        src = Path("ui/views/quotation_view.py").read_text(encoding="utf-8")
        assert "VERIFIED (TDS)" not in src
        assert "format_comparison_evidence_tier" in inspect.getsource(format_comparison_evidence_tier)


class TestCloudDemoSafeguardsPreserved:
    """Confirm existing Alpha/Gamma award gates and Beta disqualification stay enforced."""

    def test_alpha_gamma_blocked_and_beta_disqualified_on_cloud_demo(self, tmp_path):
        db_path = str(tmp_path / "cloud_demo_phase1_check.sqlite")
        assert ensure_cloud_demo_database(db_path) == "created"

        repo = VendorIQRepository(db_path=db_path)
        repo.initialize()
        service = QuotationService(repository=repo)
        brief = repo.get_brief("BRIEF-SYNTHETIC-PACKAGING-01")
        assert brief is not None

        quotations = repo.list_quotations_for_brief(brief.brief_id, latest_only=True)
        by_supp = {q.supplier_id: q for q in quotations}

        # Alpha and Gamma must still be blocked from award when TDS / lab evidence are absent
        for supp_id in ("DEMO-SYNTH-ALPHA", "DEMO-SYNTH-GAMMA"):
            with pytest.raises(DataValidationError, match="Award blocked"):
                service.accept_quotation_for_award(
                    quotation_id=by_supp[supp_id].quotation_id,
                    user_name="Buyer Safeguard Test",
                    award_notes="Should fail documentary gate.",
                )

        # Beta must remain technically disqualified in comparison and blocked from award
        matrix = service.comparison_engine.compare_quotations(quotations=quotations, brief=brief, target_currency="USD")
        rows_by_supp = {r.supplier_id: r for r in matrix.rows}
        beta_row = rows_by_supp["DEMO-SYNTH-BETA"]
        assert beta_row.mandatory_requirements_met is False
        assert beta_row.recommendation_type == ComparisonRecommendationType.NON_COMPLIANT_DISQUALIFIED
        with pytest.raises(DataValidationError, match="Award blocked"):
            service.accept_quotation_for_award(
                quotation_id=by_supp["DEMO-SYNTH-BETA"].quotation_id,
                user_name="Buyer Safeguard Test",
                award_notes="Should fail mandatory OTR requirement.",
            )
        assert format_comparison_evidence_tier(rows_by_supp["DEMO-SYNTH-ALPHA"]) != "VERIFIED (TDS)"
        assert format_comparison_evidence_tier(rows_by_supp["DEMO-SYNTH-GAMMA"]) != "VERIFIED (TDS)"
