"""
VendorIQ AI Sourcing Copilot Service (Phase 8A).

Integrates Google Gemini (via google-genai SDK) with VendorIQ's deterministic
evaluation engine, SQLite persistence, and provenance architecture.

Key Safeguards:
1. Strict Grounding: Copilot only evaluates suppliers present in SQLite.
2. Deterministic Scoring: AI never invents facts, certifications, or overrides scores/rankings.
3. Provenance Transparency: Separates VERIFIED_DATA, BUYER_SPECIFIED, AI_ASSESSMENT, and UNVERIFIED_OR_MISSING.
4. Human Review Gate: All extracted briefs and shortlists require human confirmation before action.
5. Zero Network Leakage: Safe offline fallback mode when GEMINI_API_KEY is not configured or in testing.
"""

import json
import logging
import os
import re
import uuid
from typing import List, Dict, Any, Optional

from google import genai
from google.genai import types

from config import settings
from core.models import (
    SourcingBrief,
    SourcingCriteria,
    ScoringWeights,
    SupplierProfile,
    SupplierScore,
    ExtractedSourcingRequirements,
    CopilotRecommendation,
    CopilotQueryResponse,
    DecisionGateStatus,
    DecisionLifecycleStage,
    SourcingDecisionBrief,
)
from core.provenance import ProvenanceClassification
from db.repository import VendorIQRepository
from services.data_quality_auditor import SupplierQualityAuditor, DataQualityAuditReport
from services.evaluation_engine import SupplierEvaluationEngine
from services.quotation_comparison import QuotationComparisonEngine

logger = logging.getLogger(__name__)


# Standard system prompt establishing enterprise procurement boundaries
_COPILOT_SYSTEM_INSTRUCTION = """
You are the VendorIQ AI Sourcing Copilot, an enterprise autonomous procurement intelligence assistant.

CORE RULES & ETHICAL GUARDRAILS:
1. Strict Grounding: Ground all answers and recommendations exclusively in the provided supplier records, deterministic factor scores, and audit reports.
2. No Hallucinations: NEVER invent certifications (e.g. ISO 9001, BRC, FDA), audited manufacturing capacities, revenue figures, or quality guarantees.
3. Deterministic Rankings: NEVER alter or re-rank supplier scores. Total scores and ranks are computed deterministically by the evaluation engine.
4. Evidence Boundaries:
   - Treat company descriptions and domains as UNVERIFIED_OR_MISSING (self-reported directory data).
   - Treat scorecard breakdowns as AI_ASSESSMENT (deterministic algorithmic evaluations).
   - Clearly state that employee headcount is an organizational size metric, NOT verified production capacity.
   - Flag any domain mismatches or missing facility address data as requiring mandatory manual audit.
5. No Automated Contact: You are an internal procurement intelligence copilot. You cannot send emails, contact suppliers, or issue binding purchase orders.
"""


class AISourcingCopilot:
    """
    AI-powered procurement copilot leveraging Gemini models grounded in SQLite supplier data.
    """

    def __init__(
        self,
        repository: Optional[VendorIQRepository] = None,
        evaluation_engine: Optional[SupplierEvaluationEngine] = None,
        client: Optional[genai.Client] = None,
        model_name: str = "gemini-2.5-flash",
    ):
        self.repository = repository or VendorIQRepository()
        self.evaluation_engine = evaluation_engine or SupplierEvaluationEngine(repository=self.repository)
        self.auditor = SupplierQualityAuditor()
        self.model_name = model_name

        # Initialize Gemini Client if explicitly passed or configured in settings
        self.client = client
        if self.client is None and settings.is_gemini_configured:
            try:
                raw_key = settings.get_gemini_api_key()
                self.client = genai.Client(api_key=raw_key)
            except Exception as e:
                logger.warning(f"Could not initialize Gemini Client: {e}. Defaulting to offline copilot mode.")
                self.client = None

    @property
    def is_online(self) -> bool:
        """Return True if Gemini client is initialized and available."""
        return self.client is not None

    # -------------------------------------------------------------------------
    # 1. Natural Language Sourcing Brief Parser
    # -------------------------------------------------------------------------

    def parse_natural_language_brief(self, prompt: str) -> ExtractedSourcingRequirements:
        """
        Extract structured procurement requirements from a plain English buyer prompt.
        Uses Gemini structured JSON generation if online, otherwise falls back to deterministic extraction.
        """
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise ValueError("Buyer sourcing prompt cannot be empty.")

        if self.is_online:
            try:
                return self._parse_with_gemini(clean_prompt)
            except Exception as e:
                logger.warning(f"Gemini brief parsing failed or timed out: {e}. Using deterministic parser.")

        return self._parse_deterministic_fallback(clean_prompt)

    def _parse_with_gemini(self, prompt: str) -> ExtractedSourcingRequirements:
        """Use Gemini to extract structured requirements with schema enforcement."""
        extraction_prompt = f"""
        Extract structured procurement requirements from the following buyer request into JSON format:
        Buyer Request: "{prompt}"

        Provide the following JSON structure:
        {{
            "title": "Clear concise project title",
            "category": "Main packaging or product category",
            "target_industries": ["Packaging and Containers Manufacturing"],
            "target_geographies": ["India"],
            "min_company_size": integer or null,
            "max_company_size": integer or null,
            "required_specifications": ["list of explicit technical requirements"],
            "required_certifications": ["list of explicit certifications mentioned or empty"],
            "summary": "Professional executive procurement statement summarizing the need"
        }}
        """

        response = self.client.models.generate_content(
            model=self.model_name,
            contents=extraction_prompt,
            config=types.GenerateContentConfig(
                system_instruction=_COPILOT_SYSTEM_INSTRUCTION,
                response_mime_type="application/json",
                temperature=0.1,
            ),
        )

        text = response.text.strip()
        data = json.loads(text)

        return ExtractedSourcingRequirements(
            title=data.get("title") or "Packaging Sourcing Requirement",
            category=data.get("category") or "Packaging and Containers Manufacturing",
            target_industries=data.get("target_industries") or ["Packaging and Containers Manufacturing"],
            target_geographies=data.get("target_geographies") or ["India"],
            min_company_size=data.get("min_company_size"),
            max_company_size=data.get("max_company_size"),
            required_specifications=data.get("required_specifications") or [],
            required_certifications=data.get("required_certifications") or [],
            summary=data.get("summary") or prompt,
        )

    def _parse_deterministic_fallback(self, prompt: str) -> ExtractedSourcingRequirements:
        """Rule-based fallback parser extracting structured fields when offline."""
        prompt_lower = prompt.lower()

        # Inferred Category
        if "film" in prompt_lower or "bopp" in prompt_lower or "flexible" in prompt_lower:
            category = "Flexible Packaging & Specialty Films"
        elif "corrugated" in prompt_lower or "carton" in prompt_lower or "box" in prompt_lower:
            category = "Corrugated Paper & Carton Packaging"
        elif "tin" in prompt_lower or "can" in prompt_lower:
            category = "Metal & Tin Can Packaging"
        elif "biodegradable" in prompt_lower or "compostable" in prompt_lower or "green" in prompt_lower:
            category = "Sustainable & Biodegradable Packaging"
        else:
            category = "Packaging and Containers Manufacturing"

        # Size extraction (e.g. "at least 100", "min 50 employees", "100-500 employees")
        min_size = None
        max_size = None
        size_match = re.search(r"(\d+)\s*[-to]+\s*(\d+)\s*employee", prompt_lower)
        if size_match:
            min_size = int(size_match.group(1))
            max_size = int(size_match.group(2))
        else:
            min_match = re.search(r"(?:at least|min|minimum|over)\s*(\d+)", prompt_lower)
            if min_match:
                min_size = int(min_match.group(1))

        # Certifications extraction
        certs = []
        if "iso" in prompt_lower:
            certs.append("ISO 9001")
        if "brc" in prompt_lower:
            certs.append("BRC Packaging")
        if "fda" in prompt_lower or "food grade" in prompt_lower:
            certs.append("Food Contact Grade Compliance")

        # Specifications. Preserve explicit numeric technical limits and units;
        # do not reduce a mandatory threshold to a generic keyword such as "Barrier".
        specs = []
        otr_match = re.search(
            r"\bOTR\b\s*(?:must\s+be\s*)?(<=|≤|less than or equal to|at most|<|below)\s*"
            r"(\d+(?:\.\d+)?)\s*(cc\s*/\s*m(?:2|²)\s*/\s*day|cc/m2/day|cc/m²/day)?",
            prompt,
            flags=re.IGNORECASE,
        )
        if otr_match:
            operator = "≤" if otr_match.group(1).lower() in ("<=", "≤", "less than or equal to", "at most") else "<"
            unit = re.sub(r"\s+", "", otr_match.group(3) or "cc/m²/day").replace("m2", "m²")
            specs.append(f"MANDATORY: OTR {operator} {otr_match.group(2)} {unit}")
        for kw in ["barrier", "moisture", "recyclable", "custom printing", "high burst strength", "extrusion"]:
            if kw in prompt_lower and not (kw == "barrier" and otr_match):
                specs.append(kw.capitalize())

        # Clean title
        title = f"{category} Sourcing Project"
        summary = f"Procurement brief extracted from buyer input: {prompt}. Focuses on {category} with target delivery in India."

        return ExtractedSourcingRequirements(
            title=title,
            category=category,
            target_industries=["Packaging and Containers Manufacturing"],
            target_geographies=["India"],
            min_company_size=min_size,
            max_company_size=max_size,
            required_specifications=specs,
            required_certifications=certs,
            summary=summary,
        )

    # -------------------------------------------------------------------------
    # 2. Grounded Supplier Recommendations
    # -------------------------------------------------------------------------

    def recommend_candidates(
        self,
        brief: SourcingBrief,
        query: Optional[str] = None,
        top_k: int = 5,
    ) -> List[CopilotRecommendation]:
        """
        Generate AI-synthesized supplier recommendations grounded strictly in
        SQLite evaluations and factor scorecards. Rankings and scores are strictly preserved.
        """
        suppliers = self.repository.list_suppliers(limit=100)
        if not suppliers:
            return []

        # Run or load deterministic scorecards
        runs = self.repository.list_scoring_runs_for_brief(brief.brief_id)
        if runs:
            evals = self.repository.list_evaluations_for_run(runs[0]["run_id"])
        else:
            evals = self.evaluation_engine.evaluate_and_rank_batch(
                suppliers=suppliers,
                target_industries=brief.criteria.target_industries or ["Packaging and Containers Manufacturing"],
                target_geographies=brief.criteria.target_geographies or ["India"],
                persist_to_db=True,
                brief_id=brief.brief_id,
            )

        supp_map = {s.supplier_id: s for s in suppliers}
        audit_report = self.auditor.audit_records(suppliers)
        flagged_mismatches = {f["supplier_id"]: f["reason"] for f in audit_report.flagged_suppliers_for_review}

        selected_evals = evals[:top_k]
        recommendations: List[CopilotRecommendation] = []

        for rank, sc in enumerate(selected_evals, 1):
            s = supp_map.get(sc.supplier_id)
            if not s:
                continue

            f = sc.factor_scores
            matched_caps = []
            missing_flags = []

            # Industry factor capabilities
            f_ind = f["industry_relevance"]
            matched_caps.append(f_ind.reasoning.split(".")[0])

            # Signals factor
            f_sig = f["business_signals"]
            if not f_sig.is_missing_data:
                matched_caps.append(f_sig.reasoning.split(".")[0])

            # Missing evidence flags
            if not s.headquarters_city:
                missing_flags.append("City facility address unverified in basic discovery index")
            if not s.certifications:
                missing_flags.append("No authoritative third-party registry certifications (ISO/BRC) on file")
            if s.supplier_id in flagged_mismatches:
                missing_flags.append(f"Domain mismatch alert: {flagged_mismatches[s.supplier_id]}")
            missing_flags.append("Reported headcount does not guarantee volume batch capacity; line audit required")

            # Provenance breakdown
            provenance_map = {
                "Company Attributes": "UNVERIFIED_OR_MISSING (Self-reported Crustdata directory overview)",
                "Scoring Dimensions": "AI_ASSESSMENT (Deterministic algorithmic scorecards)",
                "Buyer Requirements": "BUYER_SPECIFIED (Project brief criteria)",
                "Physical Audits": "NONE (Physical plant inspection required prior to RFP award)",
            }

            fit_rationale = (
                f"Ranked #{rank} with a deterministic score of {sc.total_score:.2f}/100. "
                f"Strong fit in {f_ind.reasoning.split('.')[0]}. "
                f"Reported headcount is {s.employee_range or 'unspecified'}. "
                f"NOTE: Initial candidate triage only; compliance audit is mandatory before commercial award."
            )

            recommendations.append(
                CopilotRecommendation(
                    supplier_id=s.supplier_id,
                    company_name=s.company_name,
                    domain=s.domain,
                    rank=rank,
                    total_score=sc.total_score,
                    fit_rationale=fit_rationale,
                    matched_capabilities=matched_caps,
                    missing_evidence_flags=missing_flags,
                    provenance_breakdown=provenance_map,
                )
            )

        return recommendations

    # -------------------------------------------------------------------------
    # 3. Interactive Sourcing Copilot Chat
    # -------------------------------------------------------------------------

    def chat_sourcing_assistant(
        self,
        message: str,
        current_brief: SourcingBrief,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> CopilotQueryResponse:
        """
        Answer buyer procurement queries grounded in active SQLite records and scorecards.
        """
        suppliers = self.repository.list_suppliers(limit=100)
        top_candidates = self.recommend_candidates(brief=current_brief, top_k=3)
        runs = self.repository.list_scoring_runs_for_brief(current_brief.brief_id)
        evals = self.repository.list_evaluations_for_run(runs[0]["run_id"]) if runs else []
        # Join supplier screening with the latest persisted quotation revision for this brief.
        quotations = self.repository.list_quotations_for_brief(current_brief.brief_id, latest_only=True)

        db_name = os.path.basename(self.repository.db_path) or "database.sqlite"

        if self.is_online:
            try:
                # Prepare grounded prompt from profiles, scorecards, and persisted quotations.
                grounded_context = self._build_grounded_context(current_brief, suppliers, evals, quotations)
                response_text = self._chat_with_gemini(message, grounded_context, history)
                return CopilotQueryResponse(
                    assistant_message=response_text,
                    recommended_suppliers=top_candidates,
                    provenance=ProvenanceClassification.AI_ASSESSMENT,
                    evidence_sources=[f"{db_name} (supplier_profiles, evaluations, latest supplier_quotations)"],
                    grounded_record_count=len(suppliers),
                    model_used=self.model_name,
                )
            except Exception as e:
                logger.warning(f"Gemini chat failed: {e}. Falling back to deterministic assistant.")

        # Deterministic offline chat response
        fallback_msg = self._build_deterministic_chat_response(message, current_brief, suppliers, evals, quotations)
        return CopilotQueryResponse(
            assistant_message=fallback_msg,
            recommended_suppliers=top_candidates,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
            evidence_sources=[f"{db_name} (Deterministic Grounding: supplier_profiles, evaluations, latest supplier_quotations)"],
            grounded_record_count=len(suppliers),
            model_used="Deterministic Fallback (Offline Mode)",
        )

    def _build_grounded_context(
        self,
        brief: SourcingBrief,
        suppliers: List[SupplierProfile],
        evaluations: List[SupplierScore],
        quotations: Optional[List[Any]] = None,
    ) -> str:
        """Build compact grounded context from supplier, evaluation, and quotation records."""
        lines = [
            f"ACTIVE BRIEF: {brief.title} (Category: Packaging and Containers Manufacturing, Target: India)",
            f"TOTAL EVALUATED CANDIDATES IN SQLITE: {len(suppliers)}",
            "\nCANDIDATE SUPPLIERS & DETERMINISTIC SCORES:",
        ]
        supplier_map = {s.supplier_id: s for s in suppliers}
        ranked_evaluations = sorted(
            (evaluation for evaluation in evaluations if evaluation.supplier_id in supplier_map),
            key=lambda evaluation: (-evaluation.total_score, evaluation.company_name),
        )[:8]
        for idx, evaluation in enumerate(ranked_evaluations, 1):
            supplier = supplier_map[evaluation.supplier_id]
            desc_snippet = (supplier.description[:100] + "...") if supplier.description else "No description"
            lines.append(
                f"- #{idx} {supplier.company_name} (Domain: {supplier.domain}, "
                f"Headcount: {supplier.employee_range or 'N/A'}, "
                f"Score: {evaluation.total_score:.1f}/100): {desc_snippet}"
            )

        if quotations:
            lines.append("\\nLATEST QUOTATIONS FOR THIS BRIEF (supplier-declared fields; not independent verification):")
            for quote in quotations:
                commercial = quote.commercial
                compliance = quote.compliance
                lines.append(
                    f"- {quote.company_name} | quotation {quote.quotation_id} v{quote.version} | status {quote.status.value} "
                    f"| price {commercial.quoted_unit_price:.4f} {commercial.quoted_currency}/unit "
                    f"| quantity {commercial.quoted_quantity or 'not provided'} | MOQ {commercial.min_order_quantity or 'not provided'} "
                    f"| lead time {commercial.lead_time_weeks or 'not provided'} weeks | Incoterms {commercial.incoterms.value} "
                    f"| OTR {compliance.otr_value or 'not provided'} cc/m²/day (supplier-declared) "
                    f"| TDS attached {compliance.has_tds_document} | standards {', '.join(compliance.test_standards_cited) or 'not provided'} "
                    f"| freight {commercial.freight_charges if commercial.freight_charges is not None else 'not provided'} "
                    f"| duties/taxes {commercial.taxes_and_duties if commercial.taxes_and_duties is not None else 'not provided'} "
                    f"| landed-cost inputs complete {commercial.are_cost_inputs_complete}"
                )
            lines.append("Quotation values are supplier-declared unless independently supported by attached evidence. Workflow status is a recorded database status.")
        else:
            lines.append("\\nLATEST QUOTATIONS: No quotation records are persisted for this active brief.")
        audit_report = self.auditor.audit_records(suppliers)
        flagged_mismatches = audit_report.flagged_suppliers_for_review
        if flagged_mismatches:
            lines.append("\nDATA QUALITY AUDIT — FLAGGED DOMAIN MISMATCHES:")
            for f in flagged_mismatches:
                lines.append(f"- {f['company_name']} -> Directory domain: '{f['domain']}' (ALERT: {f['reason']})")

        return "\n".join(lines)

    def _chat_with_gemini(
        self,
        query: str,
        grounded_context: str,
        history: Optional[List[Dict[str, str]]] = None,
    ) -> str:
        """Execute chat completion with Gemini using strict procurement system instructions."""
        prompt = f"""
        {grounded_context}

        BUYER QUERY: "{query}"

        Answer the buyer query thoroughly and professionally based ONLY on the grounded records above.
        Follow all procurement rules:
        - Never invent certifications or capacity figures.
        - Never attribute a domain or website to a supplier unless explicitly documented in the grounded records above.
        - Only reference directory domains and audit warnings that appear in the grounded records.
        - Clarify that descriptions are self-reported.
        - State clearly that physical facility audits are required before RFQ award.
        """

        response = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=_COPILOT_SYSTEM_INSTRUCTION,
                temperature=0.2,
            ),
        )
        return response.text.strip()

    def _build_deterministic_chat_response(
        self,
        query: str,
        brief: SourcingBrief,
        suppliers: List[SupplierProfile],
        evaluations: List[SupplierScore],
        quotations: Optional[List[Any]] = None,
    ) -> str:
        """Build an offline answer using persisted supplier, score, and quotation records."""
        q_lower = query.lower()
        supplier_map = {s.supplier_id: s for s in suppliers}
        ranked = sorted(evaluations, key=lambda item: item.total_score, reverse=True)
        ranked_suppliers = [
            (supplier_map[e.supplier_id], e)
            for e in ranked
            if e.supplier_id in supplier_map
        ]
        lines = [
            f"**Active brief:** {brief.title}",
            f"**Supplier records available:** {len(suppliers)}",
            "",
        ]

        # Technical-constraint questions must not be answered from directory scores.
        # OTR claims belong to quotation/evidence records; supplier profiles alone do
        # not establish a technical result. If no quotation result is persisted, say so.
        if re.search(r"\botr\b|oxygen transmission", q_lower):
            threshold_match = re.search(
                r"OTR\s*(?:must\s+be\s*)?(<=|≤|less than or equal to|at most|<)\s*(\d+(?:\.\d+)?)",
                brief.description or "",
                flags=re.IGNORECASE,
            )
            threshold_text = (
                f"**Mandatory OTR threshold in the brief:** "
                f"{'≤' if threshold_match and threshold_match.group(1).lower() in ('<=', '≤', 'less than or equal to', 'at most') else '<' if threshold_match else 'Not explicitly structured'} "
                f"{threshold_match.group(2)} cc/m²/day."
                if threshold_match else
                "**Mandatory OTR threshold:** No structured numeric threshold was found in the active brief description; buyer confirmation is required."
            )
            lines.append("**Mandatory technical requirement review — OTR**")
            lines.append(threshold_text)
            quotation_by_supplier = {quote.supplier_id: quote for quote in (quotations or [])}
            lines.append("**Supplier technical status from the latest persisted quotation records:**")
            if not quotations:
                lines.append("- No quotation records are persisted for this active brief; technical status is NOT ASSESSED for all suppliers.")
            for supplier in suppliers:
                quote = quotation_by_supplier.get(supplier.supplier_id)
                if quote is None:
                    lines.append(f"- **{supplier.company_name}: NOT ASSESSED.** No quotation-level OTR value is recorded for this supplier in the active brief.")
                    continue
                raw_otr = quote.compliance.otr_value
                numeric_match = re.search(r"\d+(?:\.\d+)?", str(raw_otr or ""))
                if numeric_match and threshold_match:
                    value = float(numeric_match.group(0))
                    limit = float(threshold_match.group(2))
                    inclusive = threshold_match.group(1).lower() in ("<=", "≤", "less than or equal to", "at most")
                    meets_limit = value <= limit if inclusive else value < limit
                    technical_result = "WITHIN SUPPLIER-DECLARED LIMIT" if meets_limit else "FAILS MANDATORY LIMIT"
                    if quote.status.value == "REJECTED":
                        technical_result = "REJECTED — " + technical_result
                else:
                    technical_result = "NOT ASSESSED — OTR value or numeric brief threshold unavailable"
                lines.append(
                    f"- **{supplier.company_name}: {technical_result}.** Quotation {quote.quotation_id} v{quote.version}, "
                    f"status {quote.status.value}; supplier-declared OTR: {raw_otr or 'not provided'} cc/m²/day."
                )
                commercial = quote.commercial
                missing_costs = []
                if not commercial.is_freight_included and commercial.freight_charges is None:
                    missing_costs.append("freight")
                if not commercial.is_tax_included and commercial.taxes_and_duties is None:
                    missing_costs.append("duties/taxes")
                lines.append(
                    f"  - TDS attached: {'Yes' if quote.compliance.has_tds_document else 'No'}; "
                    f"standards cited: {', '.join(quote.compliance.test_standards_cited) or 'not provided'}."
                )
                lines.append(
                    f"  - Commercial: {commercial.quoted_unit_price:.4f} {commercial.quoted_currency}/unit; "
                    f"quantity {commercial.quoted_quantity or 'not provided'}; MOQ {commercial.min_order_quantity or 'not provided'}; "
                    f"lead time {commercial.lead_time_weeks or 'not provided'} weeks; Incoterms {commercial.incoterms.value}; "
                    f"landed-cost inputs {'complete' if commercial.are_cost_inputs_complete else 'incomplete'}"
                    + (f" (missing {', '.join(missing_costs)})" if missing_costs else "") + "."
                )
            lines.append(
                "Supplier-declared OTR values are not independent proof of compliance. A value within the limit is only a preliminary claim-level screen. "
                "Review an authentic TDS and applicable laboratory report (for example, ASTM D3985 where appropriate), confirm test conditions and product structure, "
                "and complete buyer/facility verification before award. A rejected quotation remains ineligible unless a new reviewed quotation revision is submitted."
            )
            return "\n".join(lines)

        # Quotation-decision questions use the same deterministic comparison engine
        # as the Quotations & Analysis screen, rather than a generic evidence response.
        decision_intent = (
            ("primary" in q_lower and ("secondary" in q_lower or "quotation" in q_lower or "quote" in q_lower))
            or ("disqualified" in q_lower and ("quotation" in q_lower or "quote" in q_lower or "supplier" in q_lower))
            or ("before award" in q_lower and ("commercial" in q_lower or "evidence" in q_lower))
        )
        if decision_intent and quotations:
            matrix = QuotationComparisonEngine().compare_quotations(
                quotations=quotations,
                brief=brief,
                target_currency="USD",
            )
            lines.append("**Quotation decision review — deterministic comparison**")
            lines.append(
                "Recommendations use the same quotation comparison engine as Quotations & Analysis. "
                "Prices are supplier-declared; missing freight or duties prevent a reliable landed-cost comparison."
            )
            if matrix.primary_recommendation:
                primary = matrix.primary_recommendation
                lines.append(
                    f"\\n**Primary conditional candidate: {primary.company_name}.** "
                    f"Quoted base price: {primary.quoted_unit_price:.4f} {primary.quoted_currency}/unit; "
                    f"normalized base price: {primary.normalized_base_unit_price:.4f} {matrix.target_currency}/unit. "
                    f"Recommendation: {primary.recommendation_type.value}. {primary.recommendation_notes}"
                )
            if matrix.secondary_recommendation:
                secondary = matrix.secondary_recommendation
                lines.append(
                    f"\\n**Secondary candidate: {secondary.company_name}.** "
                    f"Quoted base price: {secondary.quoted_unit_price:.4f} {secondary.quoted_currency}/unit; "
                    f"normalized base price: {secondary.normalized_base_unit_price:.4f} {matrix.target_currency}/unit. "
                    f"Recommendation: {secondary.recommendation_type.value}. {secondary.recommendation_notes}"
                )
            for rejected in matrix.disqualified_candidates:
                reasons = "; ".join(dict.fromkeys(rejected.disqualification_reasons))
                lines.append(
                    f"\\n**Disqualified: {rejected.company_name}.** "
                    f"Quoted base price: {rejected.quoted_unit_price:.4f} {rejected.quoted_currency}/unit. "
                    f"Reason: {reasons}. A lower price cannot offset a mandatory technical failure."
                )

            lines.append("\\n**Outstanding requirements before any award**")
            for quote in quotations:
                commercial = quote.commercial
                compliance = quote.compliance
                gaps = []
                if not compliance.has_tds_document:
                    gaps.append("authentic TDS")
                gaps.append("independent OTR/WVTR laboratory reports with test conditions")
                if not commercial.is_freight_included and commercial.freight_charges is None:
                    gaps.append("freight and logistics breakdown")
                if not commercial.is_tax_included and commercial.taxes_and_duties is None:
                    gaps.append("duties and taxes breakdown")
                lines.append(
                    f"- **{quote.company_name}:** " + "; ".join(dict.fromkeys(gaps)) + ". "
                    f"Commercial terms on file: {commercial.incoterms.value}, "
                    f"{commercial.payment_terms or 'payment terms not provided'}, "
                    f"lead time {commercial.lead_time_weeks or 'not provided'} weeks."
                )
            lines.append(
                "Supplier-declared technical values are preliminary claims, not independent proof. "
                "Complete document review, test-condition validation, facility and legal-entity checks, "
                "and buyer approval before award. No award or purchase order is created by this response."
            )
            return "\\n".join(lines)
        elif decision_intent:
            lines.append("**Quotation decision review:** No quotation records are persisted for this active brief; primary/secondary recommendations cannot be established.")
            return "\\n".join(lines)

        # Handle explicit multi-supplier comparisons before broad topic keywords.
        comparison_intent = any(term in q_lower for term in ("compare", "comparison", "strongest sourcing fit", "which supplier"))
        normalized_query = re.sub(r"[^a-z0-9]+", " ", q_lower).strip()
        named_suppliers = [
            supplier for supplier in suppliers
            if re.sub(r"[^a-z0-9]+", " ", supplier.company_name.lower()).strip() in normalized_query
        ]
        if comparison_intent and len(named_suppliers) >= 2:
            audit_report = self.auditor.audit_records(named_suppliers)
            flagged_by_id = {item["supplier_id"]: item for item in audit_report.flagged_suppliers_for_review}
            rank_by_id = {evaluation.supplier_id: rank for rank, evaluation in enumerate(ranked, 1)}
            evaluation_by_id = {evaluation.supplier_id: evaluation for evaluation in ranked}
            lines.append("**Named supplier comparison — deterministic screening only**")
            for supplier in named_suppliers:
                evaluation = evaluation_by_id.get(supplier.supplier_id)
                if evaluation:
                    lines.append(f"\n**{supplier.company_name}** — Rank #{rank_by_id[supplier.supplier_id]}, score {evaluation.total_score:.1f}/100")
                else:
                    lines.append(f"\n**{supplier.company_name}** — No evaluation score recorded for this brief")
                lines.append(f"- Directory domain: `{supplier.domain}` (not independently verified)")
                if supplier.supplier_id in flagged_by_id:
                    flag = flagged_by_id[supplier.supplier_id]
                    lines.append(f"- Domain review: **FLAGGED** — {flag['reason']}")
                else:
                    lines.append("- Domain review: no mismatch flag in the current audit; this is not proof of domain ownership")
                lines.append(f"- Reported employee range: {supplier.employee_range or 'not recorded'} (not verified production capacity)")
                if supplier.certifications:
                    cert_text = "; ".join(
                        f"{cert.name} ({'verified' if cert.is_verified else 'unverified claim'})"
                        for cert in supplier.certifications
                    )
                    lines.append(f"- Profile-listed certifications: {cert_text}")
                else:
                    lines.append("- Profile-listed certifications: none recorded")
                evidence = self.repository.list_evidence_for_supplier(supplier.supplier_id)
                for category, label in (
                    ("Sustainability certifications", "Sustainability certification evidence"),
                    ("Barrier film experience", "Barrier-film evidence"),
                ):
                    records = [record for record in evidence if record.category.value == category]
                    if not records:
                        lines.append(f"- {label}: no evidence record found")
                    else:
                        for record in records:
                            claim = record.claim or "No claim text recorded"
                            lines.append(f"- {label}: {record.status.value} — {claim}")
            lines.append("\nThe highest score among the named suppliers is the strongest deterministic screening fit for this brief; it is not a verified supplier recommendation or award decision.")
            lines.append("Missing evidence means no supporting record is available here; it does not prove the supplier lacks the capability or certification. Verify certificates, technical test reports, legal identity and facility details before any commercial decision.")
            return "\n".join(lines)

        if any(term in q_lower for term in ("sustain", "green", "bio", "compost", "recycl")):
            sustainability_category = "Sustainability certifications"
            description_keywords = (
                "sustain", "green", "bio", "compost", "recycl", "water-soluble"
            )

            lines.append("**Sustainability evidence register review**")
            lines.append(
                "The status below comes from the supplier's recorded VendorIQ evidence "
                "register. A directory description or supplier claim is not independent proof."
            )

            for supplier in suppliers:
                lines.append(f"\n**{supplier.company_name}**")
                evidence_records = self.repository.list_evidence_for_supplier(
                    supplier.supplier_id
                )
                sustainability_records = [
                    record
                    for record in evidence_records
                    if getattr(record.category, "value", str(record.category))
                    == sustainability_category
                ]

                if not sustainability_records:
                    lines.append(
                        "- Sustainability certification evidence: **MISSING** — "
                        "no evidence record found in the evidence register."
                    )
                else:
                    for record in sustainability_records:
                        status = getattr(record.status, "value", str(record.status))
                        claim = record.claim or "No claim text recorded."
                        lines.append(
                            f"- Sustainability certification evidence: **{status}** — {claim}"
                        )
                        if record.source_name:
                            lines.append(f"  - Recorded source: {record.source_name}")
                        if record.source_url:
                            lines.append(f"  - Source URL: {record.source_url}")
                        if record.verified_at:
                            lines.append(
                                f"  - Recorded verification timestamp: {record.verified_at}"
                            )
                        if record.reviewer_notes:
                            lines.append(f"  - Reviewer notes: {record.reviewer_notes}")

                description = supplier.description or ""
                if any(keyword in description.lower() for keyword in description_keywords):
                    lines.append(
                        f"- Directory description: {description} "
                        "(directory information; not independently verified)"
                    )

            lines.append("")
            lines.append(
                "**How to interpret the statuses:** VERIFIED means the evidence register "
                "records the item as verified; check the cited source and document validity. "
                "SELF_REPORTED means the supplier has made a claim. UNVERIFIED means a claim "
                "exists but documentary verification is pending. MISSING means no supporting "
                "record is available; where no record exists, VendorIQ reports that explicitly."
            )
            lines.append(
                "A missing or unverified record does not prove that a supplier lacks the "
                "certification or capability. Before selection, request the current certificate, "
                "check its issuer, scope, holder name, validity dates and applicable site, and "
                "complete buyer review."
            )
            return "\n".join(lines)

        if any(term in q_lower for term in ("domain", "website", "url")) and any(term in q_lower for term in ("mismatch", "risk", "alert", "audit", "flag", "check")):
            audit_report = self.auditor.audit_records(suppliers)
            flagged = audit_report.flagged_suppliers_for_review
            lines.append("**Domain Mismatch & Verification Alerts**")
            if flagged:
                for f in flagged:
                    lines.append(
                        f"- **{f['company_name']}:** Registered directory domain is `{f['domain']}`. "
                        f"Audit Warning: {f['reason']}"
                    )
            else:
                lines.append("- No domain mismatches detected among active supplier profiles.")
            lines.append("")
            lines.append("Database Evidence Verification:")
            if flagged:
                for f in flagged:
                    lines.append(
                        f"- `{f['domain']}` is registered in directory records for **{f['company_name']}** (`{f['supplier_id']}`) — flagged for domain mismatch."
                    )
            flagged_ids = {f["supplier_id"] for f in flagged}
            matching_suppliers = [s for s in suppliers if s.supplier_id not in flagged_ids and s.domain]
            if matching_suppliers:
                for s in matching_suppliers:
                    lines.append(
                        f"- Suppliers such as **{s.company_name}** (`{s.domain}`) have matching directory domains."
                    )
            lines.append("Never infer or assume a supplier's official domain without independent DNS, documentary, or corporate registry verification.")
            return "\n".join(lines)

        if any(term in q_lower for term in ("risk", "mismatch", "alert", "missing", "gap", "evidence", "strength")):
            audit_report = self.auditor.audit_records(suppliers)
            flagged_mismatch_map = {f["supplier_id"]: f for f in audit_report.flagged_suppliers_for_review}
            lines.append("**Data Quality & Due Diligence Alerts**")
            for supplier in suppliers:
                gaps = []
                if supplier.supplier_id in flagged_mismatch_map:
                    f = flagged_mismatch_map[supplier.supplier_id]
                    gaps.append(f"domain mismatch: directory domain is '{f['domain']}' ({f['reason']})")
                if not supplier.headquarters_city:
                    gaps.append("headquarters city not recorded")
                if not supplier.certifications:
                    gaps.append("no certification listed in the supplier profile")
                if not supplier.employee_range:
                    gaps.append("employee range not recorded")
                if gaps:
                    lines.append(f"- **{supplier.company_name}:** " + "; ".join(gaps))
            lines.append("A missing field means the information is not available in VendorIQ; it does not prove the supplier lacks the capability or certification.")
            lines.append("Supplier descriptions and directory attributes are not independent verification. Confirm legal identity, facility details, capacity and technical claims before proceeding.")
            return "\n".join(lines)

        lines.append("**Top candidates by deterministic evaluation score**")
        if ranked_suppliers:
            for rank, (supplier, evaluation) in enumerate(ranked_suppliers[:3], 1):
                description = supplier.description or "No supplier description recorded."
                lines.append(
                    f"- **#{rank} {supplier.company_name} — {evaluation.total_score:.1f}/100.** "
                    f"Reported employee range: {supplier.employee_range or 'not recorded'}. "
                    f"Directory description: {description[:240]}"
                )
        else:
            lines.append("- No evaluation scores are available for this brief yet.")
        lines.append("")
        lines.append("Scores are deterministic screening assessments, not supplier certifications, verified production capacity, or award decisions.")
        return "\n".join(lines)

    # =========================================================================
    # 5. Phase B: AI Sourcing Decision Brief Narrative Synthesis
    # =========================================================================

    def synthesize_decision_brief_narrative(
        self,
        decision_brief: SourcingDecisionBrief,
    ) -> SourcingDecisionBrief:
        """
        Produce an executive decision narrative grounded solely in a deterministic
        SourcingDecisionBrief. Never modifies scores, rankings, gates, or DB state.
        """
        deterministic_text = self._build_deterministic_decision_brief_narrative(decision_brief)

        if not self.is_online:
            return decision_brief.model_copy(
                update={
                    "executive_narrative": deterministic_text,
                    "narrative_provenance": ProvenanceClassification.AI_ASSESSMENT,
                    "model_used": "Deterministic Decision Brief Engine (Offline Mode)",
                }
            )

        try:
            ai_narrative = self._synthesize_decision_brief_with_gemini(decision_brief)
            if not ai_narrative or not ai_narrative.strip():
                raise ValueError("Empty narrative returned by Gemini.")
            return decision_brief.model_copy(
                update={
                    "executive_narrative": ai_narrative.strip(),
                    "narrative_provenance": ProvenanceClassification.AI_ASSESSMENT,
                    "model_used": self.model_name,
                }
            )
        except Exception as exc:
            logger.warning(
                "Gemini decision brief synthesis failed; falling back to deterministic narrative: %s",
                exc,
            )
            return decision_brief.model_copy(
                update={
                    "executive_narrative": deterministic_text,
                    "narrative_provenance": ProvenanceClassification.AI_ASSESSMENT,
                    "model_used": f"Deterministic Decision Brief Engine (Fallback: {type(exc).__name__})",
                }
            )

    def _synthesize_decision_brief_with_gemini(
        self,
        decision_brief: SourcingDecisionBrief,
    ) -> str:
        """Call Gemini using strictly serialized facts from SourcingDecisionBrief."""
        payload = decision_brief.model_dump(mode="json")
        # Exclude narrative/governance boilerplate duplication from input prompt
        payload.pop("executive_narrative", None)
        prompt = (
            "Write a concise, buyer-ready executive narrative summarizing ONLY the verified "
            "facts, deterministic gates, evidence statuses, risks, and next actions inside this JSON "
            "SourcingDecisionBrief.\n\n"
            "STRICT RULES:\n"
            "1. Cite ONLY suppliers, ranks, scores, landed costs, currencies, IDs, and risks in the JSON.\n"
            "2. Keep supplier screening rank strictly separate from quotation rank and landed cost.\n"
            "3. Distinguish missing information / unverified claims from confirmed constraint failures.\n"
            "4. Clearly state when no candidate meets all mandatory gates.\n"
            "5. State explicitly that recommendation is a conditional fit, not a final award approval or PO.\n"
            "6. Never invent certifications, OTR/MVTR numbers, FX rates, or supplier claims.\n\n"
            f"SOURCING_DECISION_BRIEF_JSON:\n{json.dumps(payload, indent=2)}"
        )
        response = self.client.models.generate_content(
            model=self.model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                system_instruction=_COPILOT_SYSTEM_INSTRUCTION,
                temperature=0.1,
            ),
        )
        return response.text or ""

    def _build_deterministic_decision_brief_narrative(
        self,
        decision_brief: SourcingDecisionBrief,
    ) -> str:
        """Build a transparent, zero-hallucination offline executive narrative."""
        lines: List[str] = [
            f"**Executive Verdict ({decision_brief.lifecycle_stage.value}):** {decision_brief.strongest_fit_basis}",
            "",
        ]

        if decision_brief.has_compliant_candidate and decision_brief.strongest_fit_company_name:
            strongest = next(
                (
                    a for a in decision_brief.candidate_assessments
                    if a.supplier_id == decision_brief.strongest_fit_supplier_id
                ),
                None,
            )
            details = []
            if strongest is not None:
                if strongest.screening_rank is not None and strongest.screening_score is not None:
                    details.append(
                        f"screening #{strongest.screening_rank} ({strongest.screening_score:.1f}/100)"
                    )
                if strongest.quotation_summary is not None:
                    q = strongest.quotation_summary
                    q_cost = (
                        f"{q.normalized_landed_unit_cost:,.4f} {q.target_currency} landed/unit"
                        if q.normalized_landed_unit_cost is not None
                        else "incomplete landed cost"
                    )
                    details.append(f"quotation ({q.recommendation_type or q.status}, {q_cost})")
                ev = strongest.evidence_summary
                ev_note = (
                    f"{ev.verified_count}/{ev.total_categories} verified evidence categories"
                    if ev.assessed
                    else "evidence NOT ASSESSED"
                )
                details.append(ev_note)
            detail_str = "; ".join(details) if details else "meets mandatory screening criteria"
            lines.append(
                f"- **Strongest Conditional Fit:** {decision_brief.strongest_fit_company_name} "
                f"({detail_str})."
            )
        else:
            lines.append(
                "- **Strongest Conditional Fit:** None — zero evaluated suppliers satisfy all mandatory gates."
            )

        failed_suppliers = [
            a for a in decision_brief.candidate_assessments
            if a.overall_gate_status == DecisionGateStatus.FAILED
        ]
        if failed_suppliers:
            failed_names = ", ".join(a.company_name for a in failed_suppliers[:5])
            lines.append(
                f"- **Mandatory Gate Exclusions ({len(failed_suppliers)}):** {failed_names} failed one or more non-compensable constraints."
            )

        needs_review = [
            a for a in decision_brief.candidate_assessments
            if a.overall_gate_status in (DecisionGateStatus.NEEDS_REVIEW, DecisionGateStatus.NOT_ASSESSED)
        ]
        if needs_review:
            review_names = ", ".join(a.company_name for a in needs_review[:5])
            lines.append(
                f"- **Needs Human Verification ({len(needs_review)}):** {review_names} have unverified claims, missing data, or unassessed evidence (missing data is not treated as failure)."
            )

        quotes_count = sum(1 for a in decision_brief.candidate_assessments if a.quotation_summary is not None)
        compliant_quotes = sum(
            1
            for a in decision_brief.candidate_assessments
            if a.quotation_summary is not None and a.quotation_summary.mandatory_technical_met
        )
        rfq_count = sum(1 for a in decision_brief.candidate_assessments if a.rfq_id is not None)

        if decision_brief.lifecycle_stage in (
            DecisionLifecycleStage.QUOTATION_EVALUATION,
            DecisionLifecycleStage.QUOTATION_ACCEPTED_AWAITING_AWARD,
        ):
            lines.append(
                f"- **Quotation Coverage:** {quotes_count} quotation(s) evaluated in {decision_brief.target_currency}; "
                f"{compliant_quotes} technically compliant."
            )
        elif rfq_count > 0:
            lines.append(
                f"- **RFQ Progress:** {rfq_count} RFQ(s) generated across {len(decision_brief.candidate_assessments)} evaluated supplier(s); awaiting quotation comparison."
            )
        else:
            lines.append(
                f"- **Screening Scope:** {len(decision_brief.candidate_assessments)} candidate(s) evaluated deterministically; no RFQs or quotations recorded yet."
            )

        if decision_brief.next_actions:
            top_actions = "; ".join(a.action for a in decision_brief.next_actions[:3])
            lines.append(f"- **Priority Buyer Actions:** {top_actions}.")

        lines.append("")
        lines.append(decision_brief.governance_notice)
        return "\n".join(lines)

