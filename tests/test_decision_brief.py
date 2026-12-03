"""
VendorIQ Phase B Tests: AI Sourcing Decision Brief & Custom-Brief Evaluation.

Strict isolation guarantees:
- Uses only temporary SQLite databases (tmp_path) and synthetic data.
- Never reads, writes, or opens production vendoriq.sqlite or backups.
- Forces APP_MODE=OFFLINE unless using explicitly mocked Gemini client responses.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import os
import sqlite3
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from streamlit.testing.v1 import AppTest

from core.models import (
    Certification,
    DecisionEvidenceStatus,
    DecisionGateStatus,
    DecisionLifecycleStage,
    EvidenceCategory,
    EvidenceStatus,
    ExchangeRateRecord,
    ExchangeRateType,
    Incoterm,
    QuotationCommercialData,
    QuotationStatus,
    QuotationTechnicalCompliance,
    RFQBuyerInfo,
    RFQCommercialRequirements,
    RFQDocumentRecord,
    RFQProductRequirements,
    RFQStatus,
    RFQSupplierTarget,
    ScoringDimension,
    ScoringWeights,
    ShortlistItem,
    ShortlistStatus,
    SourcingBrief,
    SourcingCriteria,
    SupplierEvidenceRecord,
    SupplierProfile,
    SupplierQuotation,
    SupplierShortlist,
)
from core.provenance import ProvenanceClassification, create_verified_provenance
from db.connection import init_db
from db.repository import VendorIQRepository
from services.copilot_service import AISourcingCopilot
from services.decision_brief_service import (
    DecisionBriefService,
    format_decision_brief_markdown,
)
from services.evaluation_engine import SupplierEvaluationEngine
from services.quotation_comparison import QuotationComparisonEngine
from ui.data_service import DashboardDataService


@pytest.fixture(autouse=True)
def force_offline_mode(monkeypatch):
    """Ensure no test accidentally triggers outbound Gemini network requests."""
    monkeypatch.setenv("APP_MODE", "OFFLINE")
    monkeypatch.setenv("GEMINI_API_KEY", "")


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _table_row_counts(db_path: str) -> dict[str, int]:
    conn = sqlite3.connect(db_path)
    try:
        tables = [
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
            ).fetchall()
        ]
        return {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in tables}
    finally:
        conn.close()


@pytest.fixture
def isolated_db(tmp_path):
    """Create a fresh isolated SQLite database and repository."""
    db_path = str(tmp_path / "test_decision_brief.sqlite")
    init_db(db_path)
    return db_path, VendorIQRepository(db_path=db_path)


def _verified_cert(name: str) -> Certification:
    return Certification(
        name=name,
        issuing_body="Accredited Test Registry",
        is_verified=True,
        verification_evidence=f"Cert-{name.replace(' ', '-')}-2026",
        provenance=create_verified_provenance(
            source="Accredited Test Registry",
            evidence=f"Cert-{name.replace(' ', '-')}-2026",
        ),
    )


def _make_rfq(brief_id: str, supplier: SupplierProfile, currency: str = "USD") -> RFQDocumentRecord:
    return RFQDocumentRecord(
        rfq_id=f"RFQ-{supplier.supplier_id}",
        brief_id=brief_id,
        supplier_id=supplier.supplier_id,
        title=f"RFQ for {supplier.company_name}",
        status=RFQStatus.SENT,
        buyer_info=RFQBuyerInfo(
            buyer_organization="Synthetic Procurement Dept",
            rfq_reference=f"REF-{supplier.supplier_id}",
            response_deadline=datetime.now(timezone.utc) + timedelta(days=14),
        ),
        supplier=RFQSupplierTarget(
            supplier_id=supplier.supplier_id,
            company_name=supplier.company_name,
            domain=supplier.domain,
        ),
        product_requirements=RFQProductRequirements(
            category="Packaging",
            description="High-barrier recyclable packaging film (OTR <= 1.0 cc/m2/day).",
        ),
        commercial_requirements=RFQCommercialRequirements(
            currency=currency,
            payment_terms="Net 30",
        ),
    )


# =============================================================================
# 1. CUSTOM BRIEF EVALUATION FIX & TRACEABILITY
# =============================================================================

class TestCustomBriefEvaluationFix:
    """Verify DashboardDataService evaluates suppliers against the active brief's criteria/weights."""

    def test_custom_brief_uses_target_industry_geography_and_weights(self, isolated_db):
        _, repo = isolated_db
        custom_brief = SourcingBrief(
            brief_id="BRIEF-CUSTOM-DE-01",
            title="German Industrial Robotics & Automation",
            buyer_organization="Synthetic Industrial Group",
            description="Automated palletizing robotics in Germany.",
            criteria=SourcingCriteria(
                target_industries=["Industrial Automation"],
                target_geographies=["Germany"],
                min_company_size=50,
                weights=ScoringWeights(
                    industry_relevance=0.45,
                    geographic_fit=0.35,
                    company_size_fit=0.10,
                    business_signals=0.05,
                    data_completeness=0.05,
                ),
            ),
        )
        repo.create_brief(custom_brief)

        # Non-target supplier in India (would benefit from old hardcoded India/Packaging defaults)
        india_pkg = SupplierProfile(
            supplier_id="SUP-IN-PKG",
            company_name="Synthetic South Asia Box Works",
            domain="southasiabox.example",
            description="Packaging converter across South Asia.",
            industries=["Packaging and Containers Manufacturing"],
            headquarters_country="India",
            headquarters_city="Mumbai",
            employee_range="201-500",
            employee_count=300,
            is_synthetic=True,
        )
        # Target match in Germany
        de_robotics = SupplierProfile(
            supplier_id="SUP-DE-AUTO",
            company_name="Synthetic Rhein Automation GmbH",
            domain="rheinautomation.example",
            description="Manufacturing and industrial flexible systems in Germany.",
            industries=["Industrial Automation"],
            headquarters_country="Germany",
            headquarters_city="Munich",
            employee_range="201-500",
            employee_count=260,
            is_synthetic=True,
        )
        repo.create_supplier(india_pkg)
        repo.create_supplier(de_robotics)

        data_service = DashboardDataService(repository=repo)
        evals = data_service.get_evaluations(custom_brief.brief_id)
        assert len(evals) == 2
        assert evals[0].supplier_id == "SUP-DE-AUTO"
        assert evals[0].total_score > evals[1].total_score
        assert evals[0].weights_used.industry_relevance == 0.45
        assert evals[0].weights_used.geographic_fit == 0.35

        # Verify reevaluate_suppliers honors updated weight overrides cleanly
        new_weights = ScoringWeights(
            industry_relevance=0.10,
            geographic_fit=0.70,
            company_size_fit=0.10,
            business_signals=0.05,
            data_completeness=0.05,
        )
        reevals = data_service.reevaluate_suppliers(custom_brief.brief_id, new_weights)
        assert reevals[0].supplier_id == "SUP-DE-AUTO"
        assert reevals[0].weights_used.geographic_fit == 0.70

    def test_multi_industry_and_multi_geography_non_first_targets_and_brief_alignment(self, isolated_db):
        """
        Regression test: briefs with >=2 target_industries and >=2 target_geographies must
        consistently score suppliers matching non-first entries and align with mandatory gates.
        """
        _, repo = isolated_db
        multi_brief = SourcingBrief(
            brief_id="BRIEF-MULTI-01",
            title="Multi-Region Multi-Category Packaging & Automation Sourcing",
            buyer_organization="Synthetic Global Procurement",
            description="Sourcing Corrugated Boxes, Industrial Automation, or Flexible Barrier Films across US, Germany, and Japan.",
            criteria=SourcingCriteria(
                target_industries=[
                    "Corrugated Boxes",
                    "Industrial Automation",
                    "Flexible Barrier Films",
                ],
                target_geographies=[
                    "United States",
                    "Germany",
                    "Japan",
                ],
            ),
        )
        repo.create_brief(multi_brief)

        # Matches first targets [0], [0]
        s_first = SupplierProfile(
            supplier_id="SUP-FIRST-US",
            company_name="Synthetic Midwest Box Co",
            domain="midwestbox.example",
            description="Corrugated Boxes manufacturer serving Midwest retail.",
            industries=["Corrugated Boxes"],
            headquarters_country="United States",
            headquarters_city="Chicago",
            employee_range="201-500",
            is_synthetic=True,
        )
        # Matches non-first targets [1], [1] (Industrial Automation, Germany)
        s_nonfirst_de = SupplierProfile(
            supplier_id="SUP-NONFIRST-DE",
            company_name="Synthetic Bavaria Robotics GmbH",
            domain="bavariarobotics.example",
            description="Precision Industrial Automation equipment for smart packaging lines.",
            industries=["Industrial Automation"],
            headquarters_country="Germany",
            headquarters_city="Munich",
            employee_range="201-500",
            is_synthetic=True,
        )
        # Matches non-first targets [2], [2] (Flexible Barrier Films, Japan)
        s_nonfirst_jp = SupplierProfile(
            supplier_id="SUP-NONFIRST-JP",
            company_name="Synthetic Nippon Films KK",
            domain="nipponfilms.example",
            description="Flexible Barrier Films producer in Osaka.",
            industries=["Flexible Barrier Films"],
            headquarters_country="Japan",
            headquarters_city="Osaka",
            employee_range="201-500",
            is_synthetic=True,
        )
        # Outside all target industries and geographies
        s_outside = SupplierProfile(
            supplier_id="SUP-OUTSIDE-BR",
            company_name="Synthetic Rio Textiles Ltda",
            domain="riotextiles.example",
            description="Woven cotton textiles and apparel.",
            industries=["Textiles"],
            headquarters_country="Brazil",
            headquarters_city="Sao Paulo",
            employee_range="201-500",
            is_synthetic=True,
        )
        for s in (s_first, s_nonfirst_de, s_nonfirst_jp, s_outside):
            repo.create_supplier(s)

        # 1. Verify SupplierEvaluationEngine single-target backward compatibility + multi-target support
        engine = SupplierEvaluationEngine(repository=repo)
        legacy_single = engine.evaluate_supplier(s_first)  # Default: Packaging India
        assert legacy_single.factor_scores[ScoringDimension.GEOGRAPHIC_FIT].score == 50.0

        list_via_kw = engine.evaluate_supplier(
            s_nonfirst_de,
            target_industries=multi_brief.criteria.target_industries,
            target_geographies=multi_brief.criteria.target_geographies,
        )
        list_via_pos = engine.evaluate_supplier(
            s_nonfirst_de,
            target_industry=multi_brief.criteria.target_industries,
            target_country=multi_brief.criteria.target_geographies,
        )
        assert list_via_kw.total_score == list_via_pos.total_score
        assert list_via_kw.factor_scores[ScoringDimension.INDUSTRY_RELEVANCE].score >= 85.0
        assert list_via_kw.factor_scores[ScoringDimension.GEOGRAPHIC_FIT].score == 95.0

        # 2. Verify Decision Brief in-memory scoring + mandatory gates BEFORE persisting any scoring run
        brief_svc = DecisionBriefService(repository=repo)
        pre_decision = brief_svc.build_decision_brief(multi_brief.brief_id)
        pre_by_id = {a.supplier_id: a for a in pre_decision.candidate_assessments}

        for matched_id in ("SUP-FIRST-US", "SUP-NONFIRST-DE", "SUP-NONFIRST-JP"):
            assess = pre_by_id[matched_id]
            ind_gate = next(r for r in assess.mandatory_requirements if "Target Industry" in r.requirement)
            geo_gate = next(r for r in assess.mandatory_requirements if "Target Geography" in r.requirement)
            assert ind_gate.status == DecisionGateStatus.PASSED
            assert geo_gate.status == DecisionGateStatus.PASSED
            assert assess.screening_score > pre_by_id["SUP-OUTSIDE-BR"].screening_score

        out_assess = pre_by_id["SUP-OUTSIDE-BR"]
        assert out_assess.overall_gate_status == DecisionGateStatus.FAILED
        assert pre_decision.has_compliant_candidate is True
        assert pre_decision.strongest_fit_supplier_id in {"SUP-FIRST-US", "SUP-NONFIRST-DE", "SUP-NONFIRST-JP"}

        # 3. Verify DashboardDataService._resolve_brief_evaluation_params, get_evaluations, and reevaluate_suppliers
        data_svc = DashboardDataService(repository=repo)
        res_inds, res_geos, _ = data_svc._resolve_brief_evaluation_params(multi_brief.brief_id)
        assert res_inds == ["Corrugated Boxes", "Industrial Automation", "Flexible Barrier Films"]
        assert res_geos == ["United States", "Germany", "Japan"]

        persisted_evals = data_svc.get_evaluations(multi_brief.brief_id)
        eval_map = {e.supplier_id: e for e in persisted_evals}
        for matched_id in ("SUP-FIRST-US", "SUP-NONFIRST-DE", "SUP-NONFIRST-JP"):
            assert eval_map[matched_id].factor_scores[ScoringDimension.INDUSTRY_RELEVANCE].score >= 85.0
            assert eval_map[matched_id].factor_scores[ScoringDimension.GEOGRAPHIC_FIT].score == 95.0
            assert eval_map[matched_id].total_score > eval_map["SUP-OUTSIDE-BR"].total_score

        assert eval_map["SUP-OUTSIDE-BR"].factor_scores[ScoringDimension.GEOGRAPHIC_FIT].score == 50.0
        assert eval_map["SUP-OUTSIDE-BR"].factor_scores[ScoringDimension.INDUSTRY_RELEVANCE].score == 60.0

        # Decision Brief reading initial persisted scoring run matches in-memory decision winner & scores
        post_decision = brief_svc.build_decision_brief(multi_brief.brief_id)
        assert post_decision.strongest_fit_supplier_id == pre_decision.strongest_fit_supplier_id
        post_by_id = {a.supplier_id: a for a in post_decision.candidate_assessments}
        assert post_by_id["SUP-NONFIRST-DE"].screening_score == eval_map["SUP-NONFIRST-DE"].total_score
        assert post_by_id["SUP-NONFIRST-JP"].screening_score == eval_map["SUP-NONFIRST-JP"].total_score

        # Re-evaluating with geo-heavy weights preserves full multi-target evaluation and ranks Brazil last
        geo_weights = ScoringWeights(
            industry_relevance=0.25,
            geographic_fit=0.55,
            company_size_fit=0.10,
            business_signals=0.05,
            data_completeness=0.05,
        )
        reevals = data_svc.reevaluate_suppliers(multi_brief.brief_id, weights=geo_weights)
        assert reevals[-1].supplier_id == "SUP-OUTSIDE-BR"
        reeval_map = {e.supplier_id: e for e in reevals}
        post_reeval_decision = brief_svc.build_decision_brief(multi_brief.brief_id)
        post_reeval_by_id = {a.supplier_id: a for a in post_reeval_decision.candidate_assessments}
        assert post_reeval_by_id["SUP-NONFIRST-DE"].screening_score == reeval_map["SUP-NONFIRST-DE"].total_score
        assert post_reeval_by_id["SUP-NONFIRST-JP"].screening_score == reeval_map["SUP-NONFIRST-JP"].total_score

        # 5. Broad industry-token match discloses preliminary screening (not verified capability)
        s_broad_token = SupplierProfile(
            supplier_id="SUP-BROAD-TOK",
            company_name="Synthetic Robotics Assembly Ltd",
            domain="roboticsassembly.example",
            description="Custom factory automation lines.",  # Matches token 'automation' without exact phrase
            industries=[],
            headquarters_country="Germany",
            is_synthetic=True,
        )
        token_score = engine.evaluate_supplier(
            s_broad_token,
            target_industries=["Industrial Automation", "Precision Robotics"],
            target_geographies=["Germany", "Japan"],
        )
        ind_factor = token_score.factor_scores[ScoringDimension.INDUSTRY_RELEVANCE]
        assert ind_factor.score == 75.0
        assert ind_factor.confidence == 0.55
        assert "preliminary screening" in ind_factor.reasoning.lower()
        assert "not verified supplier capability" in ind_factor.reasoning.lower()


# =============================================================================
# 2. PRE-QUOTATION SCREENING, CONSTRAINTS, EVIDENCE & READ-ONLY INVARIANT
# =============================================================================

class TestDecisionBriefScreeningAndConstraints:
    """Verify mandatory constraint gates, missing-info semantics, evidence statuses, and strict read-only DB."""

    def test_pre_quotation_constraints_uncertainty_evidence_and_read_only(self, isolated_db):
        db_path, repo = isolated_db
        brief = SourcingBrief(
            brief_id="BRIEF-PRE-01",
            title="Synthetic Eco Film Screening",
            buyer_organization="Synthetic Foods",
            description="Sustainable Packaging Manufacturers in India with ISO 9001.",
            criteria=SourcingCriteria(
                target_industries=["Sustainable Packaging"],
                target_geographies=["India"],
                min_company_size=200,
                required_certifications=["ISO 9001"],
            ),
        )
        repo.create_brief(brief)

        # 1. Strong compliant candidate with verified cert + mixed evidence
        s_fit = SupplierProfile(
            supplier_id="SUP-FIT",
            company_name="Synthetic Bharat Eco Films",
            domain="bharateco.example",
            description="Sustainable Packaging producer of compostable films.",
            industries=["Sustainable Packaging"],
            headquarters_country="India",
            employee_range="201-500",
            employee_count=250,
            verified_certifications=[_verified_cert("ISO 9001")],
            is_synthetic=True,
        )
        # 2. Overlapping headcount band (51-200 vs >= 200 -> NEEDS_REVIEW) + NO evidence rows -> NOT ASSESSED
        s_overlap = SupplierProfile(
            supplier_id="SUP-OVERLAP",
            company_name="Synthetic Midband Packagers",
            domain="midbandpack.example",
            description="Sustainable Packaging converter.",
            industries=["Sustainable Packaging"],
            headquarters_country="India",
            employee_range="51-200",
            is_synthetic=True,
        )
        # 3. Hard failure (wrong geography + small headcount + domain mismatch)
        s_fail = SupplierProfile(
            supplier_id="SUP-FAIL",
            company_name="Synthetic Small Overseas Co",
            domain="totallyunrelatedentity.xyz",
            description="Sustainable Packaging broker.",
            industries=["Sustainable Packaging"],
            headquarters_country="Brazil",
            employee_range="11-50",
            is_synthetic=True,
        )
        for s in (s_fit, s_overlap, s_fail):
            repo.create_supplier(s)

        # Persist evidence ONLY for SUP-FIT (intentionally leave SUP-OVERLAP with 0 rows -> NOT ASSESSED)
        verified_ts = datetime.now(timezone.utc)
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EV-FIT-01",
                supplier_id="SUP-FIT",
                category=EvidenceCategory.MANUFACTURING_CAPABILITIES,
                claim="Produces sustainable packaging films.",
                status=EvidenceStatus.VERIFIED,
                source_name="Accredited Manufacturing Audit",
                source_url="https://registry.example/audit-01",
                verified_at=verified_ts,
                reviewer_notes="Audit report verified.",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EV-FIT-02",
                supplier_id="SUP-FIT",
                category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                claim="ISO 9001 QMS certificate verified.",
                status=EvidenceStatus.VERIFIED,
                source_name="Accredited Registrar",
                source_url="https://registry.example/iso-9001",
                verified_at=verified_ts,
                reviewer_notes="Certificate #ISO-9001-2026 confirmed.",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EV-FIT-03",
                supplier_id="SUP-FIT",
                category=EvidenceCategory.BARRIER_FILM_EXPERIENCE,
                claim="Claims EVOH film line on website.",
                status=EvidenceStatus.SELF_REPORTED,
                source_name="Company Website",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EV-FIT-04",
                supplier_id="SUP-FIT",
                category=EvidenceCategory.COMPANY_SIZE,
                claim="Verified facility staffing breakdown not published.",
                status=EvidenceStatus.MISSING,
                source_name="Profile Gap",
            )
        )

        # Shortlist & RFQ for SUP-FIT to exercise traceability + RFQ_IN_PROGRESS stage
        sl = SupplierShortlist(
            shortlist_id="SL-PRE-01",
            brief_id=brief.brief_id,
            name="Initial Shortlist",
        )
        repo.create_shortlist(sl)
        repo.add_item_to_shortlist(
            ShortlistItem(
                item_id="SLI-01",
                shortlist_id=sl.shortlist_id,
                supplier_id="SUP-FIT",
                status=ShortlistStatus.SHORTLISTED,
            )
        )
        repo.create_supplier_rfq(_make_rfq(brief.brief_id, s_fit))

        counts_before = _table_row_counts(db_path)
        sha_before = _file_sha256(db_path)

        data_svc = DashboardDataService(repository=repo)
        decision = data_svc.generate_decision_brief(brief.brief_id)

        counts_after = _table_row_counts(db_path)
        sha_after = _file_sha256(db_path)

        # STRICT READ-ONLY INVARIANT
        assert counts_before == counts_after
        assert sha_before == sha_after

        # Stage & Executive verdict
        assert decision.lifecycle_stage == DecisionLifecycleStage.RFQ_IN_PROGRESS
        assert decision.strongest_fit_supplier_id == "SUP-FIT"
        assert decision.has_compliant_candidate is True
        assert decision.source_traceability["rfq_ids"] == ["RFQ-SUP-FIT"]

        by_id = {a.supplier_id: a for a in decision.candidate_assessments}

        # SUP-FIT: passes mandatory gates, captures verified + self-reported + missing + not assessed
        fit_a = by_id["SUP-FIT"]
        assert fit_a.overall_gate_status == DecisionGateStatus.PASSED
        assert fit_a.evidence_summary.assessed is True
        assert fit_a.evidence_summary.verified_count == 2
        assert fit_a.evidence_summary.self_reported_count == 1
        assert fit_a.evidence_summary.missing_count == 1
        assert fit_a.evidence_summary.not_assessed_count == 3
        assert fit_a.rfq_id == "RFQ-SUP-FIT"
        assert fit_a.shortlist_status == ShortlistStatus.SHORTLISTED.value

        # SUP-OVERLAP: missing info & overlapping band MUST be NEEDS_REVIEW, NOT FAILED, and evidence NOT ASSESSED
        ov_a = by_id["SUP-OVERLAP"]
        assert ov_a.overall_gate_status == DecisionGateStatus.NEEDS_REVIEW
        head_req = next(r for r in ov_a.mandatory_requirements if "Minimum Headcount" in r.requirement)
        assert head_req.status == DecisionGateStatus.NEEDS_REVIEW
        cert_req = next(r for r in ov_a.mandatory_requirements if "ISO 9001" in r.requirement)
        assert cert_req.status == DecisionGateStatus.NEEDS_REVIEW
        assert ov_a.evidence_summary.assessed is False
        assert ov_a.evidence_summary.not_assessed_count == 7
        assert all(item.status == DecisionEvidenceStatus.NOT_ASSESSED for item in ov_a.evidence_summary.items)

        # SUP-FAIL: hard geography + headcount failure + domain quality alert
        fail_a = by_id["SUP-FAIL"]
        assert fail_a.overall_gate_status == DecisionGateStatus.FAILED
        assert fail_a.domain_mismatch_reason is not None

        # Offline narrative & Markdown formatter
        assert decision.narrative_provenance == ProvenanceClassification.AI_ASSESSMENT
        assert "Offline Mode" in decision.model_used
        assert "Synthetic Bharat Eco Films" in decision.executive_narrative
        md = format_decision_brief_markdown(decision)
        assert "Sourcing Decision Brief" in md
        assert "Verified" in md
        assert "does not constitute an approved contract award" in md

    def test_no_compliant_candidate_when_all_fail(self, isolated_db):
        _, repo = isolated_db
        brief = SourcingBrief(
            brief_id="BRIEF-ALL-FAIL",
            title="Impossible Strict Filter Brief",
            buyer_organization="Synthetic Corp",
            description="Requires Germany and >= 1000 employees.",
            criteria=SourcingCriteria(
                target_industries=["Sustainable Packaging"],
                target_geographies=["Germany"],
                min_company_size=1000,
            ),
        )
        repo.create_brief(brief)
        repo.create_supplier(
            SupplierProfile(
                supplier_id="SUP-WRONG-COUNTRY",
                company_name="Synthetic Small India Firm",
                domain="smallindia.example",
                description="Packaging workshop.",
                industries=["Sustainable Packaging"],
                headquarters_country="India",
                employee_range="11-50",
                employee_count=30,
                is_synthetic=True,
            )
        )

        decision = DecisionBriefService(repository=repo).build_decision_brief(brief.brief_id)
        assert decision.strongest_fit_supplier_id is None
        assert decision.strongest_fit_company_name is None
        assert decision.has_compliant_candidate is False
        assert decision.strongest_fit_basis == "NO_COMPLIANT_CANDIDATE"
        assert any(a.overall_gate_status == DecisionGateStatus.FAILED for a in decision.candidate_assessments)


# =============================================================================
# 3. POST-QUOTATION: OTR REJECTION, FX OVERRIDE PARITY, INCOMPLETE COST & TDS
# =============================================================================

class TestPostQuotationDecisionBrief:
    """Verify non-compensable OTR gate, FX override parity, landed-cost completeness, and governance flags."""

    def test_lowest_priced_otr_failure_rejected_and_fx_override_parity(self, isolated_db):
        _, repo = isolated_db
        brief = SourcingBrief(
            brief_id="BRIEF-POST-OTR",
            title="High-Barrier Recyclable Laminate (OTR <= 1.0)",
            buyer_organization="Synthetic CPG",
            description="Mandatory technical barrier specification: OTR <= 1.0 cc/m2/day and WVTR <= 1.0 g/m2/day.",
            criteria=SourcingCriteria(
                target_industries=["Sustainable Packaging"],
                target_geographies=["India"],
                required_certifications=["ISO 9001"],
            ),
        )
        repo.create_brief(brief)

        # Supplier 1: Higher deterministic screening score (#1), cheapest price, FAILS mandatory OTR (1.6 > 1.0)
        s_cheap = SupplierProfile(
            supplier_id="SUP-CHEAP-OTR-FAIL",
            company_name="Synthetic Cheap Barrier Films",
            domain="cheapbarrier.example",
            description="Sustainable Packaging high volume supplier in India with awards and growth.",
            industries=["Sustainable Packaging"],
            headquarters_country="India",
            employee_range="201-500",
            employee_count=350,
            verified_certifications=[_verified_cert("ISO 9001")],
            awards=["Pack Award"],
            headcount_growth_1y=15.0,
            is_synthetic=True,
        )
        # Supplier 2: Lower screening score (#2), higher INR price, PASSES OTR (0.75 <= 1.0), ACCEPTED status, NO TDS
        s_win = SupplierProfile(
            supplier_id="SUP-COMPLIANT-WIN",
            company_name="Synthetic Compliant Barrier Co",
            domain="compliantbarrier.example",
            description="Sustainable Packaging converter.",
            industries=["Sustainable Packaging"],
            headquarters_country="India",
            employee_range="51-200",
            employee_count=120,
            verified_certifications=[_verified_cert("ISO 9001")],
            is_synthetic=True,
        )
        # Supplier 3: Compliant OTR, EXW with missing freight/duty -> incomplete landed cost
        s_exw = SupplierProfile(
            supplier_id="SUP-EXW-INCOMPLETE",
            company_name="Synthetic EXW Barrier Films",
            domain="exwbarrier.example",
            description="Sustainable Packaging films.",
            industries=["Sustainable Packaging"],
            headquarters_country="India",
            employee_range="51-200",
            employee_count=110,
            verified_certifications=[_verified_cert("ISO 9001")],
            is_synthetic=True,
        )
        for s in (s_cheap, s_win, s_exw):
            repo.create_supplier(s)
            repo.create_supplier_rfq(_make_rfq(brief.brief_id, s))
            repo.create_evidence(
                SupplierEvidenceRecord(
                    evidence_id=f"EV-{s.supplier_id}",
                    supplier_id=s.supplier_id,
                    category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                    claim="ISO 9001 certificate verified.",
                    status=EvidenceStatus.VERIFIED,
                    source_name="Accredited Body",
                    source_url=f"https://registry.example/{s.supplier_id}",
                    verified_at=datetime.now(timezone.utc),
                    reviewer_notes="Confirmed valid ISO 9001 certificate.",
                )
            )

        q_cheap = SupplierQuotation(
            quotation_id="Q-CHEAP",
            rfq_id="RFQ-SUP-CHEAP-OTR-FAIL",
            supplier_id="SUP-CHEAP-OTR-FAIL",
            brief_id=brief.brief_id,
            company_name=s_cheap.company_name,
            status=QuotationStatus.UNDER_REVIEW,
            commercial=QuotationCommercialData(
                quoted_currency="USD",
                quoted_unit_price=0.40,
                quoted_quantity=100000,
                min_order_quantity=10000,
                lead_time_weeks=3,
                payment_terms="Net 30",
                incoterms=Incoterm.DDP,
                is_freight_included=True,
                is_tax_included=True,
                critical_fields_confirmed=True,
            ),
            compliance=QuotationTechnicalCompliance(
                product_category="Barrier Film",
                structure_description="Metallized BOPP",
                otr_value="1.6 cc/m2/day",  # FAILS mandatory OTR <= 1.0!
                wvtr_value="0.6 g/m2/day",
                has_tds_document=True,
                mandatory_requirements_met=False,
            ),
        )
        # Quoted 170 INR DDP -> under override USD:INR=85.0 -> 2.00 USD normalized unit landed cost
        q_win = SupplierQuotation(
            quotation_id="Q-WIN",
            rfq_id="RFQ-SUP-COMPLIANT-WIN",
            supplier_id="SUP-COMPLIANT-WIN",
            brief_id=brief.brief_id,
            company_name=s_win.company_name,
            status=QuotationStatus.ACCEPTED,
            commercial=QuotationCommercialData(
                quoted_currency="INR",
                quoted_unit_price=170.0,
                quoted_quantity=100000,
                min_order_quantity=10000,
                lead_time_weeks=4,
                payment_terms="Net 30",
                incoterms=Incoterm.DDP,
                is_freight_included=True,
                is_tax_included=True,
                critical_fields_confirmed=True,
            ),
            compliance=QuotationTechnicalCompliance(
                product_category="Barrier Film",
                structure_description="SiOx PET / PE laminate",
                otr_value="0.75 cc/m2/day",
                wvtr_value="0.55 g/m2/day",
                test_standards_cited=["ASTM D3985", "ASTM F1249"],
                certifications_offered=["ISO 9001"],
                has_tds_document=False,  # Missing TDS lab doc even though quote status is ACCEPTED
                mandatory_requirements_met=True,
            ),
        )
        q_exw = SupplierQuotation(
            quotation_id="Q-EXW",
            rfq_id="RFQ-SUP-EXW-INCOMPLETE",
            supplier_id="SUP-EXW-INCOMPLETE",
            brief_id=brief.brief_id,
            company_name=s_exw.company_name,
            status=QuotationStatus.UNDER_REVIEW,
            commercial=QuotationCommercialData(
                quoted_currency="USD",
                quoted_unit_price=3.20,
                quoted_quantity=100000,
                min_order_quantity=10000,
                lead_time_weeks=5,
                payment_terms="Net 30",
                incoterms=Incoterm.EXW,
                is_freight_included=False,
                freight_cost=None,  # Incomplete landed cost!
                is_tax_included=False,
                import_duty_pct=None,
                critical_fields_confirmed=True,
            ),
            compliance=QuotationTechnicalCompliance(
                product_category="Barrier Film",
                structure_description="AlOx PET / PE laminate",
                otr_value="0.80 cc/m2/day",
                wvtr_value="0.60 g/m2/day",
                test_standards_cited=["ASTM D3985"],
                has_tds_document=True,
                mandatory_requirements_met=True,
            ),
        )
        for q in (q_cheap, q_win, q_exw):
            repo.create_quotation(q)

        fx_override = {
            "USD:INR": ExchangeRateRecord(
                base_currency="USD",
                target_currency="INR",
                rate=85.0,
                source="Buyer FX Override",
                effective_date="2026-12-01",
                rate_type=ExchangeRateType.BUYER_OVERRIDE,
                is_outdated=False,
                is_buyer_override=True,
            )
        }

        decision = DecisionBriefService(repository=repo).build_decision_brief(
            brief_id=brief.brief_id,
            target_currency="USD",
            buyer_fx_overrides=fx_override,
        )
        direct_matrix = QuotationComparisonEngine().compare_quotations(
            quotations=[q_cheap, q_win, q_exw],
            brief=brief,
            target_currency="USD",
            buyer_fx_overrides=fx_override,
        )

        assert decision.lifecycle_stage == DecisionLifecycleStage.QUOTATION_ACCEPTED_AWAITING_AWARD
        assert decision.quotation_acceptance_count == 1
        assert decision.screening_top_supplier_id == "SUP-CHEAP-OTR-FAIL"

        # Cheapest supplier is #1 in screening but disqualified on OTR -> compliant winner selected instead!
        by_id = {a.supplier_id: a for a in decision.candidate_assessments}
        assert by_id["SUP-CHEAP-OTR-FAIL"].screening_rank == 1
        assert by_id["SUP-CHEAP-OTR-FAIL"].overall_gate_status == DecisionGateStatus.FAILED
        assert by_id["SUP-CHEAP-OTR-FAIL"].quotation_summary.mandatory_technical_met is False

        assert decision.strongest_fit_supplier_id == "SUP-COMPLIANT-WIN"
        win_a = by_id["SUP-COMPLIANT-WIN"]
        assert win_a.overall_gate_status == DecisionGateStatus.NEEDS_REVIEW
        assert not any(r.status == DecisionGateStatus.FAILED for r in win_a.mandatory_requirements)

        # FX override parity with QuotationComparisonEngine (170 INR / 85.0 = 2.0 USD normalized landed unit cost)
        direct_win_row = next(r for r in direct_matrix.rows if r.supplier_id == "SUP-COMPLIANT-WIN")
        assert win_a.quotation_summary.normalized_landed_unit_cost == direct_win_row.normalized_landed_unit_cost
        assert win_a.quotation_summary.normalized_landed_unit_cost == 2.0
        assert any("1 USD = 85.0 INR" in d for d in decision.fx_disclosures)

        # Governance & TDS checks preserved on ACCEPTED quote lacking TDS
        assert any("TDS" in m or "lab" in m.lower() for m in win_a.missing_information)
        assert any("award" in r.description.lower() for r in win_a.risks)

        # Incomplete landed cost never fabricated
        exw_a = by_id["SUP-EXW-INCOMPLETE"]
        assert exw_a.quotation_summary.normalized_landed_unit_cost is None
        assert exw_a.quotation_summary.are_cost_inputs_complete is False
        assert decision.incomplete_cost_disclosure is not None
        assert any("Commercial" in r.category for r in exw_a.risks)


# =============================================================================
# 4. GEMINI NARRATIVE SYNTHESIS, FALLBACK, IMMUTABILITY & UI SMOKE TEST
# =============================================================================

class TestDecisionBriefCopilotAndUI:
    """Verify Gemini narrative synthesis preserves deterministic facts and UI tab renders cleanly."""

    def test_mocked_gemini_and_fallback_preserve_deterministic_facts(self, isolated_db, monkeypatch):
        _, repo = isolated_db
        brief = SourcingBrief(
            brief_id="BRIEF-AI-SYNTH",
            title="Sustainable Cartons",
            buyer_organization="Synthetic Buyer",
            description="Corrugated cartons in India.",
            criteria=SourcingCriteria(
                target_industries=["Packaging"],
                target_geographies=["India"],
            ),
        )
        repo.create_brief(brief)
        repo.create_supplier(
            SupplierProfile(
                supplier_id="SUP-CARTON-1",
                company_name="Synthetic Carton Crafters",
                domain="cartoncrafters.example",
                description="Packaging and corrugated carton plant in India.",
                industries=["Packaging"],
                headquarters_country="India",
                employee_range="51-200",
                is_synthetic=True,
            )
        )
        base_brief = DecisionBriefService(repository=repo).build_decision_brief(brief.brief_id)

        # 1. Mocked online Gemini narrative
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = SimpleNamespace(
            text="Grounded conditional synthesis: Synthetic Carton Crafters (#1 screening)."
        )
        copilot = AISourcingCopilot(repository=repo, client=mock_client)
        assert copilot.is_online is True

        enriched = copilot.synthesize_decision_brief_narrative(base_brief)
        assert enriched.narrative_provenance == ProvenanceClassification.AI_ASSESSMENT
        assert "Grounded conditional synthesis" in enriched.executive_narrative
        # Deterministic values untouched
        assert enriched.strongest_fit_supplier_id == base_brief.strongest_fit_supplier_id
        assert enriched.candidate_assessments == base_brief.candidate_assessments
        assert enriched.has_compliant_candidate == base_brief.has_compliant_candidate

        # 2. Gemini exception falls back cleanly to deterministic narrative
        mock_client.models.generate_content.side_effect = RuntimeError("Simulated API timeout")
        fallback = copilot.synthesize_decision_brief_narrative(base_brief)
        assert fallback.narrative_provenance == ProvenanceClassification.AI_ASSESSMENT
        assert "Fallback: RuntimeError" in fallback.model_used
        assert "Synthetic Carton Crafters" in fallback.executive_narrative

    def test_streamlit_copilot_view_decision_brief_tab_renders_cleanly(self, isolated_db, tmp_path):
        db_path, repo = isolated_db
        brief = SourcingBrief(
            brief_id="BRIEF-UI-SMOKE",
            title="Synthetic UI Decision Brief Test",
            buyer_organization="Synthetic Ops",
            description="Recyclable packaging films in India.",
            criteria=SourcingCriteria(
                target_industries=["Packaging"],
                target_geographies=["India"],
            ),
        )
        repo.create_brief(brief)
        repo.create_supplier(
            SupplierProfile(
                supplier_id="SUP-UI-1",
                company_name="Synthetic UI Supplier Ltd",
                domain="uisupplier.example",
                description="Packaging film manufacturer in India.",
                industries=["Packaging"],
                headquarters_country="India",
                employee_range="51-200",
                is_synthetic=True,
            )
        )

        repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
        app_file = tmp_path / "ui_smoke_copilot.py"
        app_file.write_text(
            f'''import sys
sys.path.insert(0, r"{repo_root}")
from db.repository import VendorIQRepository
from ui.data_service import DashboardDataService
from ui.views.copilot_view import render_copilot_view

repo = VendorIQRepository(db_path=r"{db_path}")
ds = DashboardDataService(repository=repo)
brief = repo.get_brief("{brief.brief_id}")
supps = ds.get_all_suppliers()
evals = ds.get_evaluations("{brief.brief_id}")
render_copilot_view(service=ds, current_brief=brief, suppliers=supps, evaluations=evals)
''',
            encoding="utf-8",
        )
        at = AppTest.from_file(str(app_file))
        at.run(timeout=60)

        assert not at.exception
        markdown_texts = "\n".join(m.value for m in at.markdown)
        assert "Sourcing Decision Brief" in markdown_texts
        assert "Executive Verdict" in markdown_texts
        assert "Human Approval & Governance Notice" in markdown_texts
