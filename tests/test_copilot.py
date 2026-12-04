"""
Tests for Phase 8A: AI-Powered Sourcing Copilot.

Validates:
- Structured natural language sourcing brief parsing (mocked Gemini and deterministic fallback).
- Grounded supplier recommendations (strictly preserves deterministic scores and ranking).
- Provenance separation (VERIFIED_DATA, BUYER_SPECIFIED, AI_ASSESSMENT, UNVERIFIED_OR_MISSING).
- Missing evidence alerts and domain review warnings.
- Robustness against malformed AI outputs and offline mode.
- Interactive procurement chat assistant.
"""

import json
import pytest
import os
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from core.models import (
    SourcingBrief,
    SourcingCriteria,
    ScoringWeights,
    SupplierProfile,
    SupplierScore,
    ExtractedSourcingRequirements,
    CopilotRecommendation,
    CopilotQueryResponse,
    SupplierEvidenceRecord,
    EvidenceCategory,
    EvidenceStatus,
    Incoterm,
    QuotationCommercialData,
    QuotationStatus,
    QuotationTechnicalCompliance,
    SupplierQuotation,
)
from core.provenance import ProvenanceClassification
from db.connection import init_db
from db.repository import VendorIQRepository
from services.copilot_service import AISourcingCopilot
from services.evaluation_engine import SupplierEvaluationEngine


@pytest.fixture
def temp_db_path(tmp_path):
    """Create isolated temporary database."""
    db_file = tmp_path / "test_copilot.sqlite"
    db_path = str(db_file)
    init_db(db_path=db_path)
    return db_path


@pytest.fixture
def sample_suppliers():
    """Create sample packaging supplier profiles."""
    return [
        SupplierProfile(
            supplier_id="SUPP_1",
            company_name="Alpha Green Packaging",
            domain="alphagreen.com",
            description="Leading producer of biodegradable films, compostable pouches, and flexible packaging in India.",
            employee_range="51-200",
            headquarters_country="India",
        ),
        SupplierProfile(
            supplier_id="SUPP_2",
            company_name="Beta Corrugated Boxes Ltd",
            domain="betaboxes.in",
            description="High-volume manufacturer of corrugated boxes, cartons, and industrial shipping packaging.",
            employee_range="201-500",
            headquarters_country="India",
        ),
        SupplierProfile(
            supplier_id="SUPP_3",
            company_name="Gamma Discrepant Entity",
            domain="totallyunrelateddomain.xyz",
            description="General packaging items.",
            employee_range="2-10",
            headquarters_country="India",
        ),
    ]


@pytest.fixture
def sample_brief():
    """Create sample sourcing brief."""
    return SourcingBrief(
        brief_id="BRIEF-TEST-COPILOT-01",
        title="Eco-Friendly Packaging Sourcing",
        buyer_organization="Retail Procurement Team",
        description="Sourcing sustainable packaging manufacturers in India.",
        criteria=SourcingCriteria(
            target_industries=["Packaging and Containers Manufacturing"],
            target_geographies=["India"],
            min_company_size=50,
            max_company_size=500,
        ),
    )


class TestExtractedSourcingRequirements:
    """Test Pydantic model methods for ExtractedSourcingRequirements."""

    def test_to_sourcing_brief_conversion(self):
        """Verify converting extracted requirements to a formal SourcingBrief."""
        reqs = ExtractedSourcingRequirements(
            title="Recyclable Flexible Packaging Sourcing",
            category="Flexible Packaging",
            target_industries=["Packaging and Containers Manufacturing"],
            target_geographies=["India"],
            min_company_size=100,
            max_company_size=1000,
            required_specifications=["Moisture Barrier", "High Recyclability"],
            required_certifications=["ISO 9001"],
            summary="Sourcing recyclable films and barrier pouches in India.",
        )

        brief = reqs.to_sourcing_brief(brief_id="BRIEF-CONVERTED-01", buyer_organization="Buyer Corp")
        assert brief.brief_id == "BRIEF-CONVERTED-01"
        assert brief.title == "Recyclable Flexible Packaging Sourcing"
        assert brief.buyer_organization == "Buyer Corp"
        assert brief.criteria.min_company_size == 100
        assert brief.criteria.max_company_size == 1000
        assert "ISO 9001" in brief.criteria.required_certifications


class TestNaturalLanguageBriefParsing:
    """Tests parsing buyer plain-text requirements using mocked Gemini and fallback."""

    def test_parse_brief_with_mocked_gemini(self):
        """Test structured extraction when Gemini returns valid JSON."""
        mock_response = MagicMock()
        mock_response.text = json.dumps({
            "title": "Sustainable Compostable Packaging Sourcing",
            "category": "Biodegradable Packaging",
            "target_industries": ["Packaging and Containers Manufacturing"],
            "target_geographies": ["India"],
            "min_company_size": 50,
            "max_company_size": 500,
            "required_specifications": ["Compostable", "Water-soluble"],
            "required_certifications": ["ISO 9001"],
            "summary": "Procurement of compostable films and barrier pouches in India.",
        })

        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response

        copilot = AISourcingCopilot(client=mock_client)
        result = copilot.parse_natural_language_brief(
            "We need sustainable compostable films in India with 50-500 employees and ISO 9001."
        )

        assert isinstance(result, ExtractedSourcingRequirements)
        assert result.title == "Sustainable Compostable Packaging Sourcing"
        assert result.min_company_size == 50
        assert result.max_company_size == 500
        assert "ISO 9001" in result.required_certifications
        assert "Compostable" in result.required_specifications
        mock_client.models.generate_content.assert_called_once()

    def test_parse_brief_malformed_json_triggers_deterministic_fallback(self):
        """Test graceful fallback when Gemini returns invalid non-JSON output."""
        mock_response = MagicMock()
        mock_response.text = "I cannot fulfill this request as JSON: {invalid json..."

        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response

        copilot = AISourcingCopilot(client=mock_client)
        # Should NOT raise an exception, must gracefully return deterministic fallback
        result = copilot.parse_natural_language_brief(
            "We need corrugated boxes in India with at least 100 employees and ISO certification."
        )

        assert isinstance(result, ExtractedSourcingRequirements)
        assert "Corrugated" in result.category or "Packaging" in result.category
        assert result.min_company_size == 100
        assert "ISO 9001" in result.required_certifications

    def test_deterministic_offline_parser(self):
        """Test purely offline deterministic parser without any client."""
        copilot = AISourcingCopilot(client=None)
        assert not copilot.is_online

        result = copilot.parse_natural_language_brief(
            "Looking for biodegradable compostable films and packaging in India with 50 to 500 employees"
        )
        assert isinstance(result, ExtractedSourcingRequirements)
        assert result.min_company_size == 50
        assert result.max_company_size == 500
        assert "India" in result.target_geographies


class TestGroundedRecommendationsAndIntegrity:
    """Tests supplier recommendations grounded in SQLite evaluations."""

    def test_recommendations_preserve_deterministic_scores_and_ranking(
        self, temp_db_path, sample_suppliers, sample_brief
    ):
        """Confirm AI Copilot never alters or overrides deterministic evaluation scores."""
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)
        for s in sample_suppliers:
            repo.create_supplier(s)

        engine = SupplierEvaluationEngine(repository=repo)
        copilot = AISourcingCopilot(repository=repo, evaluation_engine=engine, client=None)

        recs = copilot.recommend_candidates(brief=sample_brief, top_k=3)

        assert len(recs) == 3
        # Verify strictly descending order
        for i in range(len(recs) - 1):
            assert recs[i].total_score >= recs[i + 1].total_score
            assert recs[i].rank == i + 1

        # Check that top candidate has highest score and matched capabilities
        top = recs[0]
        assert top.total_score > 0.0
        assert len(top.matched_capabilities) > 0
        assert len(top.missing_evidence_flags) > 0

    def test_missing_evidence_and_domain_mismatch_flags(
        self, temp_db_path, sample_suppliers, sample_brief
    ):
        """Confirm missing evidence and domain mismatch flags are surfaced in recommendations."""
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)
        for s in sample_suppliers:
            repo.create_supplier(s)

        engine = SupplierEvaluationEngine(repository=repo)
        copilot = AISourcingCopilot(repository=repo, evaluation_engine=engine, client=None)

        recs = copilot.recommend_candidates(brief=sample_brief, top_k=3)

        # Gamma Discrepant Entity should have a domain mismatch flag
        gamma_rec = next((r for r in recs if r.supplier_id == "SUPP_3"), None)
        assert gamma_rec is not None
        flags_text = " ".join(gamma_rec.missing_evidence_flags).lower()
        assert "domain mismatch" in flags_text or "city" in flags_text


class TestInteractiveChatAssistant:
    """Tests interactive chat assistant functionality."""

    def test_chat_assistant_with_mocked_gemini(self, temp_db_path, sample_suppliers, sample_brief):
        """Test grounded chat response generation using mocked Gemini."""
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)
        for s in sample_suppliers:
            repo.create_supplier(s)

        mock_response = MagicMock()
        mock_response.text = (
            "Based on the active brief criteria, Alpha Green Packaging is the top candidate "
            "for biodegradable films. Note that city headquarters and capacity are unverified."
        )
        mock_client = MagicMock()
        mock_client.models.generate_content.return_value = mock_response

        copilot = AISourcingCopilot(repository=repo, client=mock_client)
        resp = copilot.chat_sourcing_assistant(
            message="Which supplier is best for sustainable packaging?",
            current_brief=sample_brief,
        )

        assert isinstance(resp, CopilotQueryResponse)
        assert "Alpha Green Packaging" in resp.assistant_message
        assert resp.grounded_record_count == 3
        mock_client.models.generate_content.assert_called_once()

    def test_chat_assistant_deterministic_fallback(self, temp_db_path, sample_suppliers, sample_brief):
        """Test chat assistant deterministic fallback when client is None."""
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)
        for s in sample_suppliers:
            repo.create_supplier(s)

        copilot = AISourcingCopilot(repository=repo, client=None)
        resp = copilot.chat_sourcing_assistant(
            message="What are the risk factors and review flags?",
            current_brief=sample_brief,
        )

        assert isinstance(resp, CopilotQueryResponse)
        assert "Data Quality" in resp.assistant_message or "Alerts" in resp.assistant_message
        assert resp.grounded_record_count == 3


class TestNamedSupplierComparisonFallback:
    """Regression coverage for explicit supplier comparisons in offline mode."""

    def test_comparison_limits_output_to_named_suppliers_and_uses_recorded_evidence(self, temp_db_path, sample_brief):
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)
        suppliers = [
            SupplierProfile(supplier_id="A", company_name="Alpha Films", domain="alpha.example", description="Flexible packaging films", headquarters_country="India", employee_range="201-500"),
            SupplierProfile(supplier_id="B", company_name="Beta Films", domain="unrelated.example", description="Barrier film supplier", headquarters_country="India", employee_range="51-200"),
            SupplierProfile(supplier_id="C", company_name="Gamma Films", domain="gamma.example", description="Sustainable packaging", headquarters_country="India", employee_range="201-500"),
        ]
        for supplier in suppliers:
            repo.create_supplier(supplier)
        engine = SupplierEvaluationEngine(repository=repo)
        evaluations = engine.evaluate_and_rank_batch(
            suppliers=suppliers,
            target_industry="Packaging and Containers Manufacturing",
            target_country="India",
            persist_to_db=True,
            brief_id=sample_brief.brief_id,
        )
        repo.create_evidence(SupplierEvidenceRecord(
            evidence_id="EVID-ALPHA-SUST", supplier_id="A",
            category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
            claim="ISO 14001 certificate claim recorded; documentary review pending",
            status=EvidenceStatus.UNVERIFIED, source_name="Supplier directory",
        ))
        repo.create_evidence(SupplierEvidenceRecord(
            evidence_id="EVID-ALPHA-BARRIER", supplier_id="A",
            category=EvidenceCategory.BARRIER_FILM_EXPERIENCE,
            claim="Barrier film capability stated in directory profile",
            status=EvidenceStatus.SELF_REPORTED, source_name="Supplier directory",
        ))
        copilot = AISourcingCopilot(repository=repo, client=None)
        copilot.auditor = MagicMock()
        copilot.auditor.audit_records.return_value.flagged_suppliers_for_review = [
            {"supplier_id": "B", "company_name": "Beta Films", "domain": "unrelated.example", "reason": "Domain stem does not match company name."}
        ]
        response = copilot._build_deterministic_chat_response(
            "Compare Alpha Films and Beta Films. Which supplier has the strongest sourcing fit? Explain sustainability certifications, barrier film evidence and domain verification risks.",
            sample_brief, suppliers, evaluations,
        )
        assert "Alpha Films" in response and "Beta Films" in response
        assert "Gamma Films" not in response
        assert "Rank #" in response and "/100" in response
        assert "UNVERIFIED" in response and "SELF_REPORTED" in response
        assert "Domain review: **FLAGGED**" in response
        assert "no evidence record found" in response.lower()
        assert "not a verified supplier recommendation" in response
        assert "approved" not in response.lower()

    def test_general_sustainability_query_uses_recorded_evidence(
        self, temp_db_path, sample_brief
    ):
        """Verify sustainability answers use evidence-register statuses, not descriptions alone."""
        repo = VendorIQRepository(db_path=temp_db_path)
        repo.create_brief(sample_brief)

        suppliers = [
            SupplierProfile(
                supplier_id="SUST_VERIFIED",
                company_name="Verified Films Ltd",
                domain="verified.example",
                description="Sustainable flexible packaging films",
                headquarters_country="India",
                employee_range="201-500",
            ),
            SupplierProfile(
                supplier_id="SUST_SELF",
                company_name="Self Reported Films Ltd",
                domain="selfreported.example",
                description="Eco-friendly recyclable packaging",
                headquarters_country="India",
                employee_range="51-200",
            ),
            SupplierProfile(
                supplier_id="SUST_UNVERIFIED",
                company_name="Unverified Films Ltd",
                domain="unverified.example",
                description="Sustainable barrier packaging",
                headquarters_country="India",
                employee_range="51-200",
            ),
            SupplierProfile(
                supplier_id="SUST_MISSING",
                company_name="Missing Evidence Films Ltd",
                domain="missing.example",
                description="Green packaging products",
                headquarters_country="India",
                employee_range="51-200",
            ),
            SupplierProfile(
                supplier_id="SUST_NO_RECORD",
                company_name="No Record Films Ltd",
                domain="norecord.example",
                description="Flexible industrial films",
                headquarters_country="India",
                employee_range="51-200",
            ),
        ]

        for supplier in suppliers:
            repo.create_supplier(supplier)

        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EVID-SUST-VERIFIED",
                supplier_id="SUST_VERIFIED",
                category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                claim="ISO 14001 certificate recorded for sustainability management.",
                status=EvidenceStatus.VERIFIED,
                source_name="Accredited Certification Registry",
                source_url="https://example.com/iso-14001-record",
                verified_at=datetime.now(timezone.utc),
                reviewer_notes="Documentary certificate record reviewed.",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EVID-SUST-SELF",
                supplier_id="SUST_SELF",
                category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                claim="Supplier reports holding an ISO 14001 certification.",
                status=EvidenceStatus.SELF_REPORTED,
                source_name="Supplier directory",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EVID-SUST-UNVERIFIED",
                supplier_id="SUST_UNVERIFIED",
                category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                claim="Sustainability certification claim requires documentary review.",
                status=EvidenceStatus.UNVERIFIED,
                source_name="Supplier directory",
            )
        )
        repo.create_evidence(
            SupplierEvidenceRecord(
                evidence_id="EVID-SUST-MISSING",
                supplier_id="SUST_MISSING",
                category=EvidenceCategory.SUSTAINABILITY_CERTIFICATIONS,
                claim="No supporting sustainability certification information recorded.",
                status=EvidenceStatus.MISSING,
                source_name="VendorIQ evidence review",
            )
        )

        copilot = AISourcingCopilot(repository=repo, client=None)
        copilot.auditor = MagicMock()

        response = copilot._build_deterministic_chat_response(
            (
                "What sustainability evidence should a buyer verify before selecting "
                "a flexible packaging supplier? Use only available supplier records "
                "and clearly distinguish missing from unverified evidence."
            ),
            sample_brief,
            suppliers,
            [],
        )
        response_lower = response.lower()

        for supplier in suppliers:
            assert supplier.company_name in response

        assert "VERIFIED" in response
        assert "SELF_REPORTED" in response
        assert "UNVERIFIED" in response
        assert "MISSING" in response
        assert "ISO 14001" in response
        assert "no evidence record found" in response_lower
        assert "not independently verified" in response_lower
        assert "does not prove" in response_lower

class TestLiveDatabaseCopilotIntegration:
    """Integration tests running copilot against live records in vendoriq.sqlite."""

    def test_live_recommendations_match_live_evaluations(self):
        """Confirm copilot recommendations against vendoriq.sqlite match deterministic rankings."""
        if not os.path.exists("vendoriq.sqlite"):
            pytest.skip("vendoriq.sqlite not found.")

        repo = VendorIQRepository(db_path="vendoriq.sqlite")
        briefs = repo.list_briefs()
        assert len(briefs) >= 1
        brief = briefs[0]

        copilot = AISourcingCopilot(repository=repo, client=None)
        recs = copilot.recommend_candidates(brief=brief, top_k=5)

        assert len(recs) == 5
        # Verify Top 3 match exact deterministic evaluation engine
        assert recs[0].company_name == "Cosmo Films"
        assert recs[0].total_score == 81.50
        assert recs[1].company_name == "Arrow Greentech Ltd."
        assert recs[1].total_score == 79.00
        assert recs[2].company_name == "Biopac India Corporation Ltd"
        assert recs[2].total_score == 76.50


class TestCopilotDomainAttributionIntegrity:
    """Isolated tests verifying domain attribution accuracy without accessing live production database."""

    def test_copilot_domain_attribution_accuracy_isolated_database(self, temp_db_path):
        """
        Verify that Copilot domain mismatch and risk answers accurately attribute domains
        using an isolated temporary test database populated with supplier profiles and evidence:
        - ecpulse.com belongs to Biopac India Corporation Ltd (CRUST_698)
        - kediainfo.com belongs to VIKAAS PAPER FLEXO PACKAGING LIMITED (CRUST_2552)
        - cosmofilms.com belongs to Cosmo Films (no mismatch)
        - arrowgreentech.com belongs to Arrow Greentech Ltd. (no mismatch)
        - Never incorrectly attributes ecpulse.com or kediainfo.com to Cosmo Films or Arrow Greentech.
        - Strictly isolated: never reads, writes, or opens vendoriq.sqlite.
        """
        repo = VendorIQRepository(db_path=temp_db_path)
        assert repo.db_path == temp_db_path
        assert "vendoriq.sqlite" not in repo.db_path

        brief = SourcingBrief(
            brief_id="BRIEF-ISOLATED-TEST",
            title="Sustainable Packaging Sourcing Project",
            buyer_organization="EcoProcure Corp",
            description="Testing isolated copilot domain risk attribution.",
            criteria=SourcingCriteria(
                target_industries=["Packaging and Containers Manufacturing"],
                target_geographies=["India"],
                min_company_size=50,
            ),
        )
        repo.create_brief(brief)

        test_suppliers = [
            SupplierProfile(
                supplier_id="CRUST_698",
                company_name="Biopac India Corporation Ltd",
                domain="ecpulse.com",
                description="Manufacturer of biodegradable packaging and food dinnerware.",
                employee_range="201-500",
                headquarters_country="India",
                headquarters_city="Silvassa",
            ),
            SupplierProfile(
                supplier_id="CRUST_2552",
                company_name="VIKAAS PAPER FLEXO PACKAGING LIMITED",
                domain="kediainfo.com",
                description="Corrugated box division of Kedia Group.",
                employee_range="51-200",
                headquarters_country="India",
                headquarters_city="Mumbai",
            ),
            SupplierProfile(
                supplier_id="CRUST_1049",
                company_name="Cosmo Films",
                domain="cosmofilms.com",
                description="Global leader in specialty films, flexible packaging, and barrier applications.",
                employee_range="1001-5000",
                headquarters_country="India",
                headquarters_city="New Delhi",
            ),
            SupplierProfile(
                supplier_id="CRUST_356",
                company_name="Arrow Greentech Ltd.",
                domain="arrowgreentech.com",
                description="Pioneer in water-soluble films and bio-based packaging.",
                employee_range="51-200",
                headquarters_country="India",
                headquarters_city="Mumbai",
            ),
        ]
        for s in test_suppliers:
            repo.create_supplier(s)

        test_evidence = [
            SupplierEvidenceRecord(
                evidence_id="EVID-TEST-698-DOM",
                supplier_id="CRUST_698",
                category=EvidenceCategory.COMPANY_WEBSITE_DOMAIN,
                claim="Domain 'ecpulse.com' is associated with Biopac India Corporation Ltd in Crustdata directory index, but flagged for domain mismatch.",
                status=EvidenceStatus.UNVERIFIED,
                source_name="Crustdata Directory Index (Flagged)",
                reviewer_notes="Stem 'ecpulse' shares no tokens with company name.",
            ),
            SupplierEvidenceRecord(
                evidence_id="EVID-TEST-2552-DOM",
                supplier_id="CRUST_2552",
                category=EvidenceCategory.COMPANY_WEBSITE_DOMAIN,
                claim="Domain 'kediainfo.com' is associated with VIKAAS PAPER FLEXO PACKAGING LIMITED in Crustdata directory index, but flagged for domain mismatch.",
                status=EvidenceStatus.UNVERIFIED,
                source_name="Crustdata Directory Index (Flagged)",
                reviewer_notes="Stem 'kediainfo' shares no tokens with company name.",
            ),
            SupplierEvidenceRecord(
                evidence_id="EVID-TEST-1049-DOM",
                supplier_id="CRUST_1049",
                category=EvidenceCategory.COMPANY_WEBSITE_DOMAIN,
                claim="Corporate web domain: cosmofilms.com",
                status=EvidenceStatus.SELF_REPORTED,
                source_name="Crustdata Company Search",
                reviewer_notes="Domain matches company name.",
            ),
            SupplierEvidenceRecord(
                evidence_id="EVID-TEST-356-DOM",
                supplier_id="CRUST_356",
                category=EvidenceCategory.COMPANY_WEBSITE_DOMAIN,
                claim="Corporate web domain: arrowgreentech.com",
                status=EvidenceStatus.SELF_REPORTED,
                source_name="Crustdata Company Search",
                reviewer_notes="Domain matches company name.",
            ),
        ]
        for ev in test_evidence:
            repo.create_evidence(ev)

        copilot = AISourcingCopilot(repository=repo, client=None)

        resp = copilot.chat_sourcing_assistant(
            message="What are the domain mismatch risks and website alerts?",
            current_brief=brief,
        )
        msg = resp.assistant_message

        # Assert correct attribution backed by isolated database records
        assert "Biopac India Corporation Ltd" in msg and "ecpulse.com" in msg
        assert "VIKAAS PAPER FLEXO PACKAGING LIMITED" in msg and "kediainfo.com" in msg
        assert "Cosmo Films" in msg and "cosmofilms.com" in msg
        assert "Arrow Greentech Ltd." in msg and "arrowgreentech.com" in msg

        # Assert strict non-misattribution
        assert "Cosmo Films: Registered directory domain is `ecpulse.com`" not in msg
        assert "Arrow Greentech Ltd.: Registered directory domain is `kediainfo.com`" not in msg

        # Assert database isolation: evidence source reflects temp db, never production db
        assert os.path.basename(temp_db_path) in resp.evidence_sources[0]
        assert "vendoriq.sqlite" not in resp.evidence_sources[0]


class TestGroundedCopilotContextRanking:
    """Regression tests for compact, correctly ranked Gemini context."""

    def test_context_sorts_scores_tiebreaks_by_company_and_limits_to_eight(self, sample_brief):
        copilot = AISourcingCopilot(client=None)
        copilot.auditor = MagicMock()
        copilot.auditor.audit_records.return_value.flagged_suppliers_for_review = []

        suppliers = [
            SimpleNamespace(
                supplier_id=f"SUPP_{i}",
                company_name=name,
                domain=f"{name.lower()}.example",
                employee_range="51-200",
                description=f"{name} supplier profile",
            )
            for i, name in enumerate(
                ["Zulu Packaging", "Alpha Packaging", "Bravo Packaging", "Charlie Packaging",
                 "Delta Packaging", "Echo Packaging", "Foxtrot Packaging", "Golf Packaging",
                 "Hotel Packaging", "India Packaging"]
            )
        ]
        scores_by_id = {
            "SUPP_0": 99.0,
            "SUPP_1": 99.0,
            "SUPP_2": 98.0,
            "SUPP_3": 97.0,
            "SUPP_4": 96.0,
            "SUPP_5": 95.0,
            "SUPP_6": 94.0,
            "SUPP_7": 93.0,
            "SUPP_8": 92.0,
            "SUPP_9": 91.0,
        }
        evaluations = [
            SimpleNamespace(
                supplier_id=supplier.supplier_id,
                company_name=supplier.company_name,
                total_score=scores_by_id[supplier.supplier_id],
            )
            for supplier in reversed(suppliers)
        ]

        context = copilot._build_grounded_context(sample_brief, suppliers, evaluations)
        candidate_lines = [
            line for line in context.splitlines()
            if line.startswith("- #")
        ]

        assert len(candidate_lines) == 8
        assert candidate_lines[0].startswith("- #1 Alpha Packaging")
        assert "Score: 99.0/100" in candidate_lines[0]
        assert candidate_lines[1].startswith("- #2 Zulu Packaging")
        assert "Score: 99.0/100" in candidate_lines[1]
        assert all(f"- #{rank} " in candidate_lines[rank - 1] for rank in range(1, 9))
        assert "Hotel Packaging" not in context
        assert "India Packaging" not in context


class TestQuotationAwareCopilotFallback:
    """Regression tests for quotation-level grounding in offline chat."""

    def test_otr_comparison_uses_latest_quotation_records_and_preserves_rejection(
        self, temp_db_path, sample_suppliers, sample_brief
    ):
        repo = VendorIQRepository(db_path=temp_db_path)
        copilot = AISourcingCopilot(repository=repo, client=None)
        brief = sample_brief.model_copy(
            update={"description": "Mandatory OTR ≤ 1.0 cc/m²/day for flexible barrier packaging."}
        )

        def quotation(supplier_id, company_name, quote_id, status, otr, price, freight, duties):
            return SimpleNamespace(
                supplier_id=supplier_id,
                company_name=company_name,
                quotation_id=quote_id,
                version=2,
                status=SimpleNamespace(value=status),
                compliance=SimpleNamespace(
                    otr_value=otr,
                    has_tds_document=False,
                    test_standards_cited=["ASTM D3985"],
                ),
                commercial=SimpleNamespace(
                    quoted_unit_price=price,
                    quoted_currency="USD",
                    quoted_quantity=50000,
                    min_order_quantity=10000,
                    lead_time_weeks=4,
                    incoterms=SimpleNamespace(value="FOB"),
                    is_freight_included=False,
                    is_tax_included=False,
                    freight_charges=freight,
                    taxes_and_duties=duties,
                    are_cost_inputs_complete=False,
                ),
                reviewer_notes=None,
            )

        quotations = [
            quotation("SUPP_1", "Alpha Green Packaging", "QUOTE-ALPHA", "UNDER_REVIEW", "0.8", 1.52, None, None),
            quotation("SUPP_2", "Beta Corrugated Boxes Ltd", "QUOTE-BETA", "REJECTED", "1.6", 1.28, None, None),
            quotation("SUPP_3", "Gamma Discrepant Entity", "QUOTE-GAMMA", "UNDER_REVIEW", "0.9", 1.645, None, None),
        ]

        answer = copilot._build_deterministic_chat_response(
            "Compare all quotations and apply mandatory OTR compliance.",
            brief,
            sample_suppliers,
            [],
            quotations,
        )

        assert "Alpha Green Packaging: WITHIN SUPPLIER-DECLARED LIMIT" in answer
        assert "Beta Corrugated Boxes Ltd: REJECTED — FAILS MANDATORY LIMIT" in answer
        assert "Gamma Discrepant Entity: WITHIN SUPPLIER-DECLARED LIMIT" in answer
        assert "supplier-declared OTR" in answer
        assert "TDS attached: No" in answer
        assert "landed-cost inputs incomplete" in answer
        assert "independent proof of compliance" in answer

    def test_quotation_decision_question_returns_primary_secondary_and_gaps(
        self, temp_db_path, sample_suppliers, sample_brief
    ):
        repo = VendorIQRepository(db_path=temp_db_path)
        copilot = AISourcingCopilot(repository=repo, client=None)
        brief = sample_brief.model_copy(
            update={"description": "Mandatory OTR <= 1.0 cc/m2/day for flexible barrier packaging."}
        )

        def quote(supplier_id, company, quote_id, currency, price, otr, status, incoterm):
            return SupplierQuotation(
                quotation_id=quote_id,
                rfq_id=f"RFQ-{quote_id}",
                supplier_id=supplier_id,
                brief_id=brief.brief_id,
                company_name=company,
                status=QuotationStatus(status),
                commercial=QuotationCommercialData(
                    quoted_currency=currency,
                    quoted_unit_price=price,
                    quoted_quantity=50000,
                    min_order_quantity=10000,
                    lead_time_weeks=4,
                    payment_terms="Net 30",
                    incoterms=Incoterm(incoterm),
                    freight_charges=None,
                    taxes_and_duties=None,
                    is_freight_included=False,
                    is_tax_included=False,
                ),
                compliance=QuotationTechnicalCompliance(
                    product_category="Flexible Barrier Packaging",
                    structure_description="PET / Met-BOPP / PE",
                    otr_value=otr,
                    wvtr_value="0.6",
                    test_standards_cited=["ASTM D3985", "ASTM F1249"],
                    has_tds_document=False,
                    mandatory_requirements_met=(float(otr) <= 1.0),
                    disqualification_reasons=(
                        ["Supplier-declared OTR 1.6 cc/m2/day exceeds mandatory maximum 1.0 cc/m2/day."]
                        if float(otr) > 1.0 else []
                    ),
                ),
            )

        quotations = [
            quote("SUPP_1", "Alpha Green Packaging", "QUOTE-ALPHA", "USD", 1.52, "0.8", "UNDER_REVIEW", "FOB"),
            quote("SUPP_2", "Beta Corrugated Boxes Ltd", "QUOTE-BETA", "USD", 1.28, "1.6", "REJECTED", "FOB"),
            quote("SUPP_3", "Gamma Discrepant Entity", "QUOTE-GAMMA", "INR", 139.0, "0.9", "UNDER_REVIEW", "EXW"),
        ]

        answer = copilot._build_deterministic_chat_response(
            "Explain why Alpha is the primary quotation candidate, why Beta is disqualified, "
            "why Gamma is the secondary candidate, and list outstanding evidence and commercial requirements before award.",
            brief,
            sample_suppliers,
            [],
            quotations,
        )

        assert "Primary conditional candidate: Alpha Green Packaging" in answer
        assert "Secondary candidate: Gamma Discrepant Entity" in answer
        assert "Disqualified: Beta Corrugated Boxes Ltd" in answer
        assert "authentic TDS" in answer
        assert "independent OTR/WVTR laboratory reports" in answer
        assert "freight and logistics breakdown" in answer
        assert "duties and taxes breakdown" in answer
        assert "No award or purchase order is created" in answer

    def test_otr_comparison_does_not_infer_values_when_no_quotations_exist(
        self, temp_db_path, sample_suppliers, sample_brief
    ):
        repo = VendorIQRepository(db_path=temp_db_path)
        copilot = AISourcingCopilot(repository=repo, client=None)
        brief = sample_brief.model_copy(
            update={"description": "Mandatory OTR ≤ 1.0 cc/m²/day."}
        )

        answer = copilot._build_deterministic_chat_response(
            "Compare suppliers against the OTR requirement.",
            brief,
            sample_suppliers,
            [],
            [],
        )

        assert "No quotation records are persisted" in answer
        assert "NOT ASSESSED" in answer
