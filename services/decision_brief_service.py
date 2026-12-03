"""
VendorIQ Sourcing Decision Brief Service (Phase B).

Synthesizes a read-only, evidence-grounded Sourcing Decision Brief across:
- Active Sourcing Brief criteria & weights
- Deterministic supplier evaluations
- Discovery hard constraints & uncertainty analysis
- 7-category Evidence & Trust register (read-only)
- Supplier Data Quality Auditor domain alerts
- Shortlists, supplier RFQs, and quotation comparison matrices

Strictly read-only: NEVER writes to SQLite, persists evidence, alters scores,
invents missing data, or issues approvals/POs/emails.
"""

from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from core.exceptions import DataValidationError
from core.models import (
    DecisionBuyerAction,
    DecisionEvidenceItem,
    DecisionEvidenceStatus,
    DecisionEvidenceSummary,
    DecisionGateStatus,
    DecisionLifecycleStage,
    DecisionMandatoryRequirementResult,
    DecisionQuotationSummary,
    DecisionRiskItem,
    DecisionSupplierAssessment,
    EvidenceCategory,
    EvidenceStatus,
    ExchangeRateRecord,
    QuotationComparisonMatrix,
    QuotationComparisonRow,
    QuotationStatus,
    RFQDocumentRecord,
    SourcingBrief,
    SourcingDecisionBrief,
    SupplierEvidenceRecord,
    SupplierProfile,
    SupplierScore,
)
from core.provenance import ProvenanceClassification
from db.repository import VendorIQRepository
from services.data_quality_auditor import SupplierAuditItem, SupplierQualityAuditor
from services.discovery_service import _employee_range_bounds
from services.evaluation_engine import SupplierEvaluationEngine
from services.quotation_comparison import QuotationComparisonEngine


class DecisionBriefService:
    """
    Deterministic, read-only aggregator producing a traceable SourcingDecisionBrief.
    """

    def __init__(
        self,
        repository: Optional[VendorIQRepository] = None,
        auditor: Optional[SupplierQualityAuditor] = None,
        comparison_engine: Optional[QuotationComparisonEngine] = None,
    ):
        self.repository = repository or VendorIQRepository()
        self.auditor = auditor or SupplierQualityAuditor()
        self.comparison_engine = comparison_engine or QuotationComparisonEngine()

    def build_decision_brief(
        self,
        brief_id: str,
        target_currency: str = "USD",
        buyer_fx_overrides: Optional[Dict[str, ExchangeRateRecord]] = None,
    ) -> SourcingDecisionBrief:
        """
        Assemble a complete SourcingDecisionBrief strictly from existing database
        records and pure in-memory deterministic computations (zero SQLite writes).
        """
        brief = self.repository.get_brief(brief_id)
        if not brief:
            raise DataValidationError(f"Sourcing brief '{brief_id}' not found.")

        t_curr = target_currency.upper().strip()
        suppliers = self.repository.list_suppliers(limit=100)

        # 1. Load existing evaluations or evaluate purely in memory (persist_to_db=False)
        runs = self.repository.list_scoring_runs_for_brief(brief_id)
        scoring_run_id: Optional[str] = None
        if runs:
            scoring_run_id = runs[0]["run_id"]
            evaluations = self.repository.list_evaluations_for_run(scoring_run_id)
        elif suppliers:
            target_industries = (
                [ind.strip() for ind in brief.criteria.target_industries if ind and ind.strip()]
                if brief.criteria.target_industries
                else []
            ) or ["Packaging and Containers Manufacturing"]
            target_geographies = (
                [geo.strip() for geo in brief.criteria.target_geographies if geo and geo.strip()]
                if brief.criteria.target_geographies
                else []
            ) or ["India"]
            in_memory_engine = SupplierEvaluationEngine(
                repository=self.repository,
                weights=brief.criteria.weights,
            )
            evaluations = in_memory_engine.evaluate_and_rank_batch(
                suppliers=suppliers,
                target_industries=target_industries,
                target_geographies=target_geographies,
                persist_to_db=False,
                brief_id=brief_id,
            )
        else:
            evaluations = []

        ranked_evals = sorted(evaluations, key=lambda sc: (-sc.total_score, sc.company_name))
        eval_by_supp: Dict[str, SupplierScore] = {sc.supplier_id: sc for sc in ranked_evals}
        rank_by_supp: Dict[str, int] = {
            sc.supplier_id: idx for idx, sc in enumerate(ranked_evals, 1)
        }

        # 2. Data quality audit (pure in-memory)
        audit_report = self.auditor.audit_records(suppliers)
        audit_by_supp: Dict[str, SupplierAuditItem] = {
            item.supplier_id: item for item in audit_report.supplier_audit_items
        }

        # 3. Shortlists & RFQs (pure SQLite reads)
        shortlist_status_by_supp = self._load_shortlist_statuses(brief_id)
        rfq_by_supp = self._load_latest_rfqs_by_supplier(brief_id)

        # 4. Quotations & Comparison Matrix (pure SQLite read + in-memory comparison)
        quotes = self.repository.list_quotations_for_brief(brief_id, latest_only=True)
        matrix: Optional[QuotationComparisonMatrix] = None
        comp_row_by_supp: Dict[str, QuotationComparisonRow] = {}
        quote_by_supp: Dict[str, Any] = {q.supplier_id: q for q in quotes}
        if quotes:
            matrix = self.comparison_engine.compare_quotations(
                quotations=quotes,
                brief=brief,
                target_currency=t_curr,
                buyer_fx_overrides=buyer_fx_overrides,
            )
            comp_row_by_supp = {row.supplier_id: row for row in matrix.rows}

        # 5. Assemble per-supplier assessments (sorted deterministically by screening rank/name)
        ordered_suppliers = sorted(
            suppliers,
            key=lambda s: (rank_by_supp.get(s.supplier_id, 10**6), s.company_name),
        )

        assessments: List[DecisionSupplierAssessment] = []
        collected_evidence_ids: List[str] = []
        for supp in ordered_suppliers:
            ev_records = self.repository.list_evidence_for_supplier(supp.supplier_id)
            collected_evidence_ids.extend(r.evidence_id for r in ev_records)
            assessment = self._assess_supplier(
                brief=brief,
                supplier=supp,
                score=eval_by_supp.get(supp.supplier_id),
                rank=rank_by_supp.get(supp.supplier_id),
                scoring_run_id=scoring_run_id,
                audit_item=audit_by_supp.get(supp.supplier_id),
                evidence_records=ev_records,
                shortlist_status=shortlist_status_by_supp.get(supp.supplier_id),
                rfq=rfq_by_supp.get(supp.supplier_id),
                quote=quote_by_supp.get(supp.supplier_id),
                comp_row=comp_row_by_supp.get(supp.supplier_id),
                target_currency=t_curr,
            )
            assessments.append(assessment)

        assessment_by_supp = {a.supplier_id: a for a in assessments}

        # 6. Lifecycle stage
        accepted_count = sum(1 for q in quotes if q.status == QuotationStatus.ACCEPTED)
        if accepted_count > 0:
            lifecycle_stage = DecisionLifecycleStage.QUOTATION_ACCEPTED_AWAITING_AWARD
        elif quotes:
            lifecycle_stage = DecisionLifecycleStage.QUOTATION_EVALUATION
        elif rfq_by_supp:
            lifecycle_stage = DecisionLifecycleStage.RFQ_IN_PROGRESS
        else:
            lifecycle_stage = DecisionLifecycleStage.PRE_RFQ_SCREENING

        # 7. Separate Screening Top vs Quotation Recommended vs Overall Strongest Fit
        screening_top_id: Optional[str] = None
        screening_top_name: Optional[str] = None
        screening_top_score: Optional[float] = None
        if ranked_evals:
            top_sc = ranked_evals[0]
            screening_top_id = top_sc.supplier_id
            screening_top_name = top_sc.company_name
            screening_top_score = top_sc.total_score

        quotation_rec_id: Optional[str] = None
        quotation_rec_name: Optional[str] = None
        if matrix and matrix.primary_recommendation:
            quotation_rec_id = matrix.primary_recommendation.supplier_id
            quotation_rec_name = matrix.primary_recommendation.company_name

        strongest_id: Optional[str] = None
        strongest_name: Optional[str] = None
        strongest_basis = "NO_COMPLIANT_CANDIDATE"
        has_compliant = False

        if quotes and matrix:
            # Post-quotation: candidate must pass quotation technical compliance, have comparable FX,
            # and not fail mandatory brief hard gates. Preserves comparison matrix ordering.
            eligible_rows: List[QuotationComparisonRow] = []
            for row in matrix.rows:
                assess = assessment_by_supp.get(row.supplier_id)
                gate_ok = assess is not None and assess.overall_gate_status != DecisionGateStatus.FAILED
                if row.mandatory_requirements_met and row.is_price_comparable and gate_ok:
                    eligible_rows.append(row)

            if matrix.are_all_landed_costs_complete:
                eligible_rows.sort(
                    key=lambda x: (
                        x.normalized_landed_unit_cost
                        if x.normalized_landed_unit_cost is not None
                        else float("inf"),
                        -x.overall_comparison_score,
                        x.company_name,
                    )
                )
            else:
                eligible_rows.sort(
                    key=lambda x: (
                        x.normalized_base_unit_price
                        if x.normalized_base_unit_price is not None
                        else float("inf"),
                        -x.overall_comparison_score,
                        x.company_name,
                    )
                )

            if eligible_rows:
                winner_row = eligible_rows[0]
                strongest_id = winner_row.supplier_id
                strongest_name = winner_row.company_name
                has_compliant = True
                if not winner_row.are_cost_inputs_complete:
                    strongest_basis = (
                        "QUOTATION_COMPARISON_CONDITIONAL (Cost Incomplete; Buyer Verification Required)"
                    )
                else:
                    strongest_basis = (
                        "QUOTATION_COMPARISON_CONDITIONAL (Human Review & Approval Required)"
                    )
        else:
            # Pre-quotation: eligible candidates must not fail mandatory brief constraints.
            eligible_pre = [
                a for a in assessments if a.overall_gate_status != DecisionGateStatus.FAILED
            ]
            eligible_pre.sort(
                key=lambda a: (
                    0 if a.overall_gate_status == DecisionGateStatus.PASSED else 1,
                    -(a.screening_score or 0.0),
                    a.company_name,
                )
            )
            if eligible_pre:
                winner = eligible_pre[0]
                strongest_id = winner.supplier_id
                strongest_name = winner.company_name
                has_compliant = True
                strongest_basis = "PRE_QUOTATION_SCREENING_CONDITIONAL (RFQ & Evidence Verification Required)"

        # 8. FX & Landed-cost disclosures
        fx_disclosures: List[str] = []
        if matrix and matrix.fx_rates_used:
            for curr_code, fx_rec in sorted(matrix.fx_rates_used.items()):
                if curr_code == t_curr:
                    continue
                fx_disclosures.append(
                    f"{curr_code}->{t_curr}: Rate {fx_rec.rate} "
                    f"(1 {fx_rec.base_currency} = {fx_rec.rate} {fx_rec.target_currency}; "
                    f"Type: {fx_rec.rate_type.value}, Source: {fx_rec.source}, Date: {fx_rec.effective_date})"
                    + (" [OUTDATED >60 DAYS]" if fx_rec.is_outdated else "")
                )

        incomplete_cost_disclosure: Optional[str] = None
        if matrix and not matrix.are_all_landed_costs_complete:
            incomplete_cost_disclosure = matrix.comparison_notes

        # 9. Global next actions (deduplicated, ordered)
        next_actions = self._assemble_global_actions(
            lifecycle_stage=lifecycle_stage,
            has_compliant=has_compliant,
            assessments=assessments,
            strongest_id=strongest_id,
        )

        # 10. Traceability manifest
        source_traceability = {
            "brief_id": brief.brief_id,
            "scoring_run_id": scoring_run_id or "IN_MEMORY_EVALUATION",
            "supplier_ids": [s.supplier_id for s in ordered_suppliers],
            "evidence_ids": sorted(set(collected_evidence_ids)),
            "rfq_ids": sorted({r.rfq_id for r in rfq_by_supp.values()}),
            "quotation_ids": sorted({f"{q.quotation_id} (v{q.version})" for q in quotes}),
        }

        return SourcingDecisionBrief(
            brief_id=brief.brief_id,
            brief_title=brief.title,
            buyer_organization=brief.buyer_organization,
            generated_at=datetime.now(timezone.utc),
            target_currency=t_curr,
            lifecycle_stage=lifecycle_stage,
            strongest_fit_supplier_id=strongest_id,
            strongest_fit_company_name=strongest_name,
            strongest_fit_basis=strongest_basis,
            has_compliant_candidate=has_compliant,
            screening_top_supplier_id=screening_top_id,
            screening_top_company_name=screening_top_name,
            screening_top_score=screening_top_score,
            quotation_recommended_supplier_id=quotation_rec_id,
            quotation_recommended_company_name=quotation_rec_name,
            quotation_acceptance_count=accepted_count,
            fx_disclosures=fx_disclosures,
            incomplete_cost_disclosure=incomplete_cost_disclosure,
            candidate_assessments=assessments,
            next_actions=next_actions,
            source_traceability=source_traceability,
            executive_narrative="",
            narrative_provenance=ProvenanceClassification.AI_ASSESSMENT,
            model_used="Deterministic Decision Brief Engine (Offline Mode)",
        )

    def _load_shortlist_statuses(self, brief_id: str) -> Dict[str, str]:
        """Read shortlist membership statuses for the active brief without mutating DB."""
        statuses: Dict[str, str] = {}
        for sl in self.repository.list_shortlists_for_brief(brief_id):
            for item in self.repository.list_items_for_shortlist(sl.shortlist_id):
                statuses[item.supplier_id] = item.status.value
        return statuses

    def _load_latest_rfqs_by_supplier(self, brief_id: str) -> Dict[str, RFQDocumentRecord]:
        """Read supplier RFQs for the active brief, keeping the latest per supplier."""
        rfq_map: Dict[str, RFQDocumentRecord] = {}
        for rfq in self.repository.list_supplier_rfqs(brief_id=brief_id):
            existing = rfq_map.get(rfq.supplier_id)
            if not existing or rfq.updated_at >= existing.updated_at:
                rfq_map[rfq.supplier_id] = rfq
        return rfq_map

    def _assess_supplier(
        self,
        brief: SourcingBrief,
        supplier: SupplierProfile,
        score: Optional[SupplierScore],
        rank: Optional[int],
        scoring_run_id: Optional[str],
        audit_item: Optional[SupplierAuditItem],
        evidence_records: List[SupplierEvidenceRecord],
        shortlist_status: Optional[str],
        rfq: Optional[RFQDocumentRecord],
        quote: Optional[Any],
        comp_row: Optional[QuotationComparisonRow],
        target_currency: str,
    ) -> DecisionSupplierAssessment:
        """Build complete read-only assessment for a single supplier."""
        mandatory_reqs: List[DecisionMandatoryRequirementResult] = []
        risks: List[DecisionRiskItem] = []
        actions: List[DecisionBuyerAction] = []
        missing_info: List[str] = []
        unverified_claims: List[str] = []

        # --- Mandatory checks from Brief Criteria ---
        self._evaluate_brief_constraints(brief, supplier, evidence_records, mandatory_reqs)

        # --- Evidence Summary (STRICTLY READ-ONLY) ---
        evidence_summary = self._build_read_only_evidence_summary(
            evidence_records, missing_info, unverified_claims, risks
        )

        # --- Profile missing attributes & Domain Mismatch ---
        domain_mismatch_reason: Optional[str] = None
        if audit_item and audit_item.suspicious_domain_mismatch:
            domain_mismatch_reason = (
                audit_item.mismatch_reason
                or f"Domain '{supplier.domain}' does not align with '{supplier.company_name}'."
            )
            risks.append(
                DecisionRiskItem(
                    category="Data Quality",
                    severity="HIGH",
                    description=f"Domain mismatch flagged for `{supplier.domain}`: {domain_mismatch_reason}",
                    source=f"SupplierQualityAuditor ({supplier.supplier_id})",
                )
            )
            actions.append(
                DecisionBuyerAction(
                    priority=1,
                    action=f"Verify corporate domain ownership for {supplier.company_name} (`{supplier.domain}`)",
                    target_view="🛡️ Evidence & Trust",
                    rationale="Domain stem mismatch requires DNS/WHOIS confirmation before external contact.",
                    supplier_id=supplier.supplier_id,
                )
            )

        if not supplier.headquarters_city:
            missing_info.append("Headquarters city unspecified in supplier profile")
            risks.append(
                DecisionRiskItem(
                    category="Data Quality",
                    severity="MEDIUM",
                    description="City-level facility address is missing; confirm manufacturing plant address.",
                    source=f"SupplierProfile ({supplier.supplier_id})",
                )
            )

        # Always disclose directory headcount vs capacity rule
        risks.append(
            DecisionRiskItem(
                category="Evidence",
                severity="INFO",
                description=(
                    f"Directory headcount ({supplier.employee_range or 'unspecified'}) indicates organizational "
                    "size only, not verified production line capacity."
                ),
                source=f"SupplierProfile ({supplier.supplier_id})",
            )
        )

        # --- Quotation Summary & Technical/Commercial Gates ---
        quotation_summary: Optional[DecisionQuotationSummary] = None
        if quote is not None and comp_row is not None:
            prov_refs = {
                k: (v.page_or_cell_reference or v.extraction_method.value)
                for k, v in quote.commercial.provenance_map.items()
            }
            fx_rec = comp_row.fx_rate_applied
            quotation_summary = DecisionQuotationSummary(
                quotation_id=comp_row.quotation_id,
                rfq_id=comp_row.rfq_id,
                version=comp_row.version,
                status=comp_row.status.value,
                quoted_currency=comp_row.quoted_currency,
                quoted_unit_price=comp_row.quoted_unit_price,
                target_currency=target_currency,
                normalized_base_unit_price=comp_row.normalized_base_unit_price,
                normalized_landed_unit_cost=comp_row.normalized_landed_unit_cost,
                are_cost_inputs_complete=comp_row.are_cost_inputs_complete,
                landed_cost_explanation=comp_row.landed_cost_explanation,
                fx_source=fx_rec.source if fx_rec else None,
                fx_effective_date=fx_rec.effective_date if fx_rec else None,
                fx_rate=fx_rec.rate if fx_rec else None,
                is_fx_outdated=bool(fx_rec and fx_rec.is_outdated),
                is_fx_buyer_override=bool(fx_rec and fx_rec.is_buyer_override),
                mandatory_technical_met=comp_row.mandatory_requirements_met,
                disqualification_reasons=list(comp_row.disqualification_reasons),
                has_tds_document=comp_row.has_tds_document,
                recommendation_type=comp_row.recommendation_type.value,
                recommendation_notes=comp_row.recommendation_notes,
                field_provenance_refs=prov_refs,
            )

            quote_src = f"Quotation {comp_row.quotation_id} (v{comp_row.version})"
            if comp_row.mandatory_requirements_met:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement="Quotation Mandatory Technical Compliance",
                        status=DecisionGateStatus.PASSED,
                        source=quote_src,
                        detail="Meets brief technical rules based on supplier-submitted parameters.",
                    )
                )
            else:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement="Quotation Mandatory Technical Compliance",
                        status=DecisionGateStatus.FAILED,
                        source=quote_src,
                        detail="; ".join(comp_row.disqualification_reasons)
                        or "Mandatory technical specification failed.",
                    )
                )
                risks.append(
                    DecisionRiskItem(
                        category="Technical",
                        severity="HIGH",
                        description=(
                            "Non-compensable technical disqualification: "
                            + ("; ".join(comp_row.disqualification_reasons) or "Mandatory threshold failed.")
                        ),
                        source=quote_src,
                    )
                )

            if comp_row.status in (QuotationStatus.RECEIVED, QuotationStatus.PARSED):
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement="Buyer Confirmation of Extracted Quotation Fields",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=quote_src,
                        detail=f"Quotation status is {comp_row.status.value}; critical fields await human confirmation.",
                    )
                )
                actions.append(
                    DecisionBuyerAction(
                        priority=1,
                        action=f"Confirm extracted commercial fields for {supplier.company_name} ({comp_row.quotation_id})",
                        target_view="💰 Quotations & Analysis",
                        rationale="Human confirmation is required before reliance in award review.",
                        supplier_id=supplier.supplier_id,
                    )
                )

            if not comp_row.are_cost_inputs_complete:
                missing_info.append(
                    f"Incomplete landed cost inputs ({comp_row.incoterms.value}): freight and/or duties missing"
                )
                risks.append(
                    DecisionRiskItem(
                        category="Commercial",
                        severity="MEDIUM",
                        description=comp_row.landed_cost_explanation,
                        source=quote_src,
                    )
                )
                actions.append(
                    DecisionBuyerAction(
                        priority=2,
                        action=f"Request itemized freight and duty charges from {supplier.company_name}",
                        target_view="💰 Quotations & Analysis",
                        rationale="Landed cost is incomplete and cannot be safely inferred.",
                        supplier_id=supplier.supplier_id,
                    )
                )

            if not comp_row.is_price_comparable:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Currency Normalization ({comp_row.quoted_currency}->{target_currency})",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=quote_src,
                        detail="FX rate unavailable; excluded from normalized price comparison without buyer override.",
                    )
                )

            is_barrier_brief = any(
                tok in f"{brief.title} {brief.description}".lower()
                for tok in ("barrier", "evoh", "alu foil", "high barrier", "otr", "wvtr")
            )
            if is_barrier_brief and not comp_row.has_tds_document:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement="Authentic Technical Data Sheet (TDS) / Lab Report",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=quote_src,
                        detail=(
                            "No TDS attached; barrier claims remain unverified (TDS alone also does not certify supplier)."
                        ),
                    )
                )
                missing_info.append("Technical Data Sheet (TDS) and ASTM lab report missing from quotation")
                risks.append(
                    DecisionRiskItem(
                        category="Compliance",
                        severity="HIGH",
                        description="Barrier performance claims lack supporting TDS/lab report; contract award blocked.",
                        source=quote_src,
                    )
                )
                actions.append(
                    DecisionBuyerAction(
                        priority=1,
                        action=f"Obtain authentic TDS & ASTM barrier lab report from {supplier.company_name}",
                        target_view="💰 Quotations & Analysis",
                        rationale="Mandatory before barrier contract award authorization.",
                        supplier_id=supplier.supplier_id,
                    )
                )
            elif comp_row.has_tds_document:
                risks.append(
                    DecisionRiskItem(
                        category="Compliance",
                        severity="INFO",
                        description=(
                            "TDS indicator present on quotation; buyer must still authenticate lab certificate "
                            "and issuer separately (TDS does not establish third-party supplier certification)."
                        ),
                        source=quote_src,
                    )
                )

            if comp_row.status == QuotationStatus.ACCEPTED:
                actions.append(
                    DecisionBuyerAction(
                        priority=2,
                        action=f"Complete formal contract award approval & manual PO execution for {supplier.company_name}",
                        target_view="💰 Quotations & Analysis",
                        rationale="Accepted quotation status does not automatically authorize an award or issue a PO.",
                        supplier_id=supplier.supplier_id,
                    )
                )

        # --- Overall Gate Aggregation ---
        if any(r.status == DecisionGateStatus.FAILED for r in mandatory_reqs):
            overall_gate = DecisionGateStatus.FAILED
        elif (
            any(r.status in (DecisionGateStatus.NEEDS_REVIEW, DecisionGateStatus.NOT_ASSESSED) for r in mandatory_reqs)
            or not evidence_summary.assessed
            or evidence_summary.verified_count == 0
        ):
            overall_gate = DecisionGateStatus.NEEDS_REVIEW
        else:
            overall_gate = DecisionGateStatus.PASSED

        # Add action when evidence was never assessed or verification is absent
        if not evidence_summary.assessed:
            actions.append(
                DecisionBuyerAction(
                    priority=2,
                    action=f"Run Evidence & Trust audit for {supplier.company_name}",
                    target_view="🛡️ Evidence & Trust",
                    rationale="Existing evidence register has 0 assessed records for this supplier.",
                    supplier_id=supplier.supplier_id,
                )
            )

        return DecisionSupplierAssessment(
            supplier_id=supplier.supplier_id,
            company_name=supplier.company_name,
            domain=supplier.domain,
            is_synthetic=supplier.is_synthetic,
            screening_score=score.total_score if score else None,
            screening_rank=rank,
            evaluation_id=getattr(score, "evaluation_id", None) if score else None,
            scoring_run_id=scoring_run_id,
            overall_gate_status=overall_gate,
            mandatory_requirements=mandatory_reqs,
            evidence_summary=evidence_summary,
            missing_information=sorted(set(missing_info)),
            unverified_claims=sorted(set(unverified_claims)),
            domain_mismatch_reason=domain_mismatch_reason,
            shortlist_status=shortlist_status,
            rfq_id=rfq.rfq_id if rfq else None,
            rfq_status=rfq.status.value if rfq else None,
            quotation_summary=quotation_summary,
            risks=risks,
            recommended_actions=actions,
        )

    def _evaluate_brief_constraints(
        self,
        brief: SourcingBrief,
        supplier: SupplierProfile,
        evidence_records: List[SupplierEvidenceRecord],
        mandatory_reqs: List[DecisionMandatoryRequirementResult],
    ) -> None:
        """Evaluate brief geography, industry, headcount, and certification rules read-only."""
        src = f"SourcingBrief ({brief.brief_id}) / SupplierProfile ({supplier.supplier_id})"

        # 1. Geography
        if brief.criteria.target_geographies:
            targets_lower = {g.strip().lower() for g in brief.criteria.target_geographies}
            country = (supplier.headquarters_country or "").strip()
            if not country or country.lower() == "unknown":
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Geography ({', '.join(brief.criteria.target_geographies)})",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=src,
                        detail="Supplier country is 'Unknown' or unspecified; confirm operating country.",
                    )
                )
            elif country.lower() in targets_lower:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Geography ({', '.join(brief.criteria.target_geographies)})",
                        status=DecisionGateStatus.PASSED,
                        source=src,
                        detail=f"Profile headquarters country '{country}' matches brief target.",
                    )
                )
            else:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Geography ({', '.join(brief.criteria.target_geographies)})",
                        status=DecisionGateStatus.FAILED,
                        source=src,
                        detail=f"Headquarters country '{country}' is outside target {brief.criteria.target_geographies}.",
                    )
                )

        # 2. Industry
        if brief.criteria.target_industries:
            target_inds = {i.strip().lower() for i in brief.criteria.target_industries if i.strip()}
            supp_inds = {i.strip().lower() for i in supplier.industries if i.strip()}
            desc_lower = (supplier.description or "").lower()
            if (
                supp_inds & target_inds
                or any(ti in si for si in supp_inds for ti in target_inds)
                or any(ti in desc_lower for ti in target_inds)
            ):
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Industry ({', '.join(brief.criteria.target_industries)})",
                        status=DecisionGateStatus.PASSED,
                        source=src,
                        detail="Preliminary screening match: profile/directory overview aligns with target industry criteria (NOT verified supplier capability).",
                    )
                )
            elif not supp_inds and not desc_lower.strip():
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Industry ({', '.join(brief.criteria.target_industries)})",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=src,
                        detail="Industry tags and company description are missing; confirm product scope.",
                    )
                )
            else:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Target Industry ({', '.join(brief.criteria.target_industries)})",
                        status=DecisionGateStatus.FAILED,
                        source=src,
                        detail=f"Recorded industries ({supplier.industries or ['None']}) do not match target.",
                    )
                )

        # 3. Minimum headcount (never treats overlapping band or missing range as confirmed pass/fail)
        min_size = brief.criteria.min_company_size
        if min_size is not None:
            if supplier.employee_count is not None:
                if supplier.employee_count >= min_size:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.PASSED,
                            source=src,
                            detail=f"Recorded headcount ({supplier.employee_count}) meets minimum.",
                        )
                    )
                else:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.FAILED,
                            source=src,
                            detail=f"Recorded headcount ({supplier.employee_count}) is below minimum ({min_size}).",
                        )
                    )
            else:
                bounds = _employee_range_bounds(supplier.employee_range)
                if bounds is None:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.NEEDS_REVIEW,
                            source=src,
                            detail=f"Employee count/range is missing; cannot confirm >= {min_size}.",
                        )
                    )
                elif bounds[1] < min_size:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.FAILED,
                            source=src,
                            detail=f"Directory range '{supplier.employee_range}' is strictly below minimum ({min_size}).",
                        )
                    )
                elif bounds[0] < min_size:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.NEEDS_REVIEW,
                            source=src,
                            detail=f"Directory range '{supplier.employee_range}' overlaps minimum {min_size}; human verification required.",
                        )
                    )
                else:
                    mandatory_reqs.append(
                        DecisionMandatoryRequirementResult(
                            requirement=f"Minimum Headcount (>= {min_size})",
                            status=DecisionGateStatus.PASSED,
                            source=src,
                            detail=f"Directory range '{supplier.employee_range}' lower bound meets minimum ({min_size}).",
                        )
                    )

        # 4. Maximum headcount
        max_size = brief.criteria.max_company_size
        if max_size is not None:
            if supplier.employee_count is not None:
                status = DecisionGateStatus.PASSED if supplier.employee_count <= max_size else DecisionGateStatus.FAILED
                detail = f"Recorded headcount ({supplier.employee_count}) vs maximum ({max_size})."
            else:
                bounds = _employee_range_bounds(supplier.employee_range)
                if bounds is None:
                    status = DecisionGateStatus.NEEDS_REVIEW
                    detail = f"Employee count/range missing; cannot confirm <= {max_size}."
                elif bounds[0] > max_size:
                    status = DecisionGateStatus.FAILED
                    detail = f"Directory range '{supplier.employee_range}' exceeds maximum ({max_size})."
                elif bounds[1] > max_size:
                    status = DecisionGateStatus.NEEDS_REVIEW
                    detail = f"Directory range '{supplier.employee_range}' upper bound exceeds {max_size}; review required."
                else:
                    status = DecisionGateStatus.PASSED
                    detail = f"Directory range '{supplier.employee_range}' within maximum ({max_size})."
            mandatory_reqs.append(
                DecisionMandatoryRequirementResult(
                    requirement=f"Maximum Headcount (<= {max_size})",
                    status=status,
                    source=src,
                    detail=detail,
                )
            )

        # 5. Required certifications (missing/unverified requires verification, never auto-fail)
        verified_cert_names = {c.name.strip().lower() for c in supplier.verified_certifications}
        all_cert_names = {c.name.strip().lower() for c in supplier.certifications}
        verified_ev_claims = " ".join(
            r.claim.lower() for r in evidence_records if r.status == EvidenceStatus.VERIFIED
        )
        for req_cert in brief.criteria.required_certifications:
            req_l = req_cert.strip().lower()
            if any(req_l in v or v in req_l for v in verified_cert_names) or req_l in verified_ev_claims:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Certification: {req_cert}",
                        status=DecisionGateStatus.PASSED,
                        source=src,
                        detail="Verified certification record on file.",
                    )
                )
            elif any(req_l in c or c in req_l for c in all_cert_names):
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Certification: {req_cert}",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=src,
                        detail=f"'{req_cert}' listed without third-party verification proof; request certificate.",
                    )
                )
            else:
                mandatory_reqs.append(
                    DecisionMandatoryRequirementResult(
                        requirement=f"Certification: {req_cert}",
                        status=DecisionGateStatus.NEEDS_REVIEW,
                        source=src,
                        detail=f"No '{req_cert}' record in VendorIQ (missing data is not failure; confirm with supplier).",
                    )
                )

    def _build_read_only_evidence_summary(
        self,
        evidence_records: List[SupplierEvidenceRecord],
        missing_info: List[str],
        unverified_claims: List[str],
        risks: List[DecisionRiskItem],
    ) -> DecisionEvidenceSummary:
        """Build 7-category evidence summary purely from persisted DB rows (no generation/writes)."""
        total_cats = len(EvidenceCategory)
        if not evidence_records:
            items = [
                DecisionEvidenceItem(
                    evidence_id=None,
                    category=cat.value,
                    status=DecisionEvidenceStatus.NOT_ASSESSED,
                    claim="Evidence has not been assessed in the Evidence & Trust register.",
                    source_name=None,
                    source_url=None,
                )
                for cat in EvidenceCategory
            ]
            missing_info.append("Evidence & Trust register has not yet been assessed for this supplier")
            return DecisionEvidenceSummary(
                assessed=False,
                total_categories=total_cats,
                not_assessed_count=total_cats,
                items=items,
            )

        rec_by_cat = {r.category: r for r in evidence_records}
        items: List[DecisionEvidenceItem] = []
        counts = {
            DecisionEvidenceStatus.VERIFIED: 0,
            DecisionEvidenceStatus.SELF_REPORTED: 0,
            DecisionEvidenceStatus.UNVERIFIED: 0,
            DecisionEvidenceStatus.MISSING: 0,
            DecisionEvidenceStatus.NOT_ASSESSED: 0,
        }

        for cat in EvidenceCategory:
            rec = rec_by_cat.get(cat)
            if rec is None:
                st = DecisionEvidenceStatus.NOT_ASSESSED
                counts[st] += 1
                items.append(
                    DecisionEvidenceItem(
                        evidence_id=None,
                        category=cat.value,
                        status=st,
                        claim="Category has not been assessed in SQLite.",
                    )
                )
                missing_info.append(f"{cat.value}: Not assessed")
                continue

            st = DecisionEvidenceStatus(rec.status.value)
            counts[st] += 1
            items.append(
                DecisionEvidenceItem(
                    evidence_id=rec.evidence_id,
                    category=cat.value,
                    status=st,
                    claim=rec.claim,
                    source_name=rec.source_name,
                    source_url=rec.source_url,
                )
            )
            if st == DecisionEvidenceStatus.MISSING:
                missing_info.append(f"{cat.value} ({rec.evidence_id}): Missing in profile/register")
            elif st in (DecisionEvidenceStatus.SELF_REPORTED, DecisionEvidenceStatus.UNVERIFIED):
                unverified_claims.append(f"{cat.value} [{st.value}] ({rec.evidence_id}): {rec.claim}")

        if counts[DecisionEvidenceStatus.VERIFIED] == 0:
            risks.append(
                DecisionRiskItem(
                    category="Evidence",
                    severity="MEDIUM",
                    description="Zero categories carry independent VERIFIED documentary proof (0/7).",
                    source="Evidence & Trust Register",
                )
            )

        return DecisionEvidenceSummary(
            assessed=True,
            total_categories=total_cats,
            verified_count=counts[DecisionEvidenceStatus.VERIFIED],
            self_reported_count=counts[DecisionEvidenceStatus.SELF_REPORTED],
            unverified_count=counts[DecisionEvidenceStatus.UNVERIFIED],
            missing_count=counts[DecisionEvidenceStatus.MISSING],
            not_assessed_count=counts[DecisionEvidenceStatus.NOT_ASSESSED],
            items=items,
        )

    def _assemble_global_actions(
        self,
        lifecycle_stage: DecisionLifecycleStage,
        has_compliant: bool,
        assessments: List[DecisionSupplierAssessment],
        strongest_id: Optional[str],
    ) -> List[DecisionBuyerAction]:
        """Compile deduplicated, prioritized buyer next actions across candidates."""
        actions: List[DecisionBuyerAction] = []
        seen_keys: set[tuple[str, Optional[str]]] = set()

        # Prioritize strongest candidate's actions first
        ordered = sorted(
            assessments,
            key=lambda a: (0 if a.supplier_id == strongest_id else 1, a.screening_rank or 999),
        )
        for assess in ordered:
            for act in assess.recommended_actions:
                key = (act.action, act.supplier_id)
                if key not in seen_keys:
                    seen_keys.add(key)
                    actions.append(act)

        if lifecycle_stage == DecisionLifecycleStage.PRE_RFQ_SCREENING and has_compliant:
            actions.append(
                DecisionBuyerAction(
                    priority=2,
                    action="Shortlist strongest conditional-fit candidate(s) and generate tailored RFQs",
                    target_view="📝 RFQ Preparation",
                    rationale="No supplier RFQs exist yet for this brief; human review required before dispatch.",
                    supplier_id=strongest_id,
                )
            )
        elif not has_compliant:
            actions.append(
                DecisionBuyerAction(
                    priority=1,
                    action="Review brief mandatory constraints or source additional candidates",
                    target_view="🔍 Supplier Discovery",
                    rationale="No candidate currently satisfies all mandatory requirements.",
                    supplier_id=None,
                )
            )

        return sorted(actions, key=lambda a: a.priority)[:12]


def format_decision_brief_markdown(brief: SourcingDecisionBrief) -> str:
    """Format a SourcingDecisionBrief into a buyer-ready Markdown report."""
    total_candidates = len(brief.candidate_assessments)
    compliant_candidates = sum(
        1 for a in brief.candidate_assessments if a.overall_gate_status == DecisionGateStatus.PASSED
    )
    quotes_received = sum(1 for a in brief.candidate_assessments if a.quotation_summary is not None)
    compliant_quotes = sum(
        1
        for a in brief.candidate_assessments
        if a.quotation_summary is not None and a.quotation_summary.mandatory_technical_met
    )

    lines: List[str] = [
        f"# Sourcing Decision Brief: {brief.brief_title}",
        "",
        f"- **Brief ID:** `{brief.brief_id}`",
        f"- **Buyer Organization:** {brief.buyer_organization}",
        f"- **Generated At:** {brief.generated_at.isoformat()}",
        f"- **Lifecycle Stage:** {brief.lifecycle_stage.value}",
        f"- **Strongest Fit Basis:** {brief.strongest_fit_basis}",
    ]
    if brief.has_compliant_candidate and brief.strongest_fit_company_name:
        lines.append(
            f"- **Strongest Conditional Fit:** {brief.strongest_fit_company_name} "
            f"(`{brief.strongest_fit_supplier_id}`)"
        )
    else:
        lines.append("- **Strongest Conditional Fit:** None (no candidate satisfies all mandatory gates)")

    if brief.screening_top_company_name:
        scr_score_str = f"{brief.screening_top_score:.1f}/100" if brief.screening_top_score is not None else "N/A"
        lines.append(
            f"- **Screening #1:** {brief.screening_top_company_name} (`{brief.screening_top_supplier_id}`, {scr_score_str})"
        )
    if brief.quotation_recommended_company_name:
        lines.append(
            f"- **Quotation Recommendation:** {brief.quotation_recommended_company_name} (`{brief.quotation_recommended_supplier_id}`)"
        )

    lines.append(
        f"- **Candidates Evaluated:** {total_candidates} | "
        f"**Gate-Passed Candidates:** {compliant_candidates} | "
        f"**Quotations Evaluated:** {quotes_received} | "
        f"**Technically Compliant Quotations:** {compliant_quotes}"
    )
    if brief.fx_disclosures:
        lines.append(f"- **FX Disclosures ({brief.target_currency}):** {'; '.join(brief.fx_disclosures)}")
    if brief.incomplete_cost_disclosure:
        lines.append(f"- **Landed Cost Completeness Disclosure:** {brief.incomplete_cost_disclosure}")

    if brief.executive_narrative:
        lines.extend(
            [
                "",
                "## Executive Narrative",
                brief.executive_narrative,
                f"*Narrative Provenance: {brief.narrative_provenance.value} | Model: {brief.model_used}*",
            ]
        )

    lines.extend(["", "## Candidate Summary (Screening vs Quotation & Mandatory Gates)"])
    for assess in brief.candidate_assessments:
        scr_str = (
            f"#{assess.screening_rank} ({assess.screening_score:.1f}/100)"
            if assess.screening_score is not None and assess.screening_rank is not None
            else "N/A"
        )
        quote_str = "None received"
        if assess.quotation_summary is not None:
            q = assess.quotation_summary
            cost_str = (
                f"{q.normalized_landed_unit_cost:,.4f} {q.target_currency}"
                if q.normalized_landed_unit_cost is not None
                else "Incomplete"
            )
            base_str = (
                f"{q.normalized_base_unit_price:,.4f} {q.target_currency}"
                if q.normalized_base_unit_price is not None
                else "N/A"
            )
            quote_str = (
                f"{q.recommendation_type or 'Evaluated'} | Landed Unit Cost: {cost_str} | "
                f"Base Unit Price: {base_str} | "
                f"Compliant: {'Yes' if q.mandatory_technical_met else 'No'} | Status: {q.status}"
            )
        ev = assess.evidence_summary
        ev_str = (
            f"{ev.verified_count}/{ev.total_categories} Verified, "
            f"{ev.self_reported_count} Self-Reported, {ev.unverified_count} Unverified, "
            f"{ev.missing_count} Missing"
            if ev.assessed
            else f"NOT ASSESSED ({ev.not_assessed_count}/{ev.total_categories})"
        )
        lines.extend(
            [
                "",
                f"### {assess.company_name} (`{assess.supplier_id}`)"
                + (" [Synthetic Demo]" if assess.is_synthetic else ""),
                f"- **Overall Mandatory Gate:** {assess.overall_gate_status.value}",
                f"- **Screening Rank & Score:** {scr_str} (Eval `{assess.evaluation_id or 'N/A'}`, Run `{assess.scoring_run_id or 'N/A'}`)",
                f"- **Quotation & Landed Cost:** {quote_str}",
                f"- **Evidence Status:** {ev_str}",
                f"- **Shortlist / RFQ:** {assess.shortlist_status or 'Not shortlisted'} / "
                f"{assess.rfq_status or 'No RFQ'}" + (f" (`{assess.rfq_id}`)" if assess.rfq_id else ""),
            ]
        )
        if assess.mandatory_requirements:
            lines.append("- **Mandatory Checks:**")
            for req in assess.mandatory_requirements:
                lines.append(f"  - [{req.status.value}] {req.requirement}: {req.detail}")
        if assess.missing_information:
            lines.append("- **Missing Information (not counted as failure):**")
            for m in assess.missing_information:
                lines.append(f"  - {m}")
        if assess.unverified_claims:
            lines.append("- **Unverified / Self-Reported Claims:**")
            for u in assess.unverified_claims:
                lines.append(f"  - {u}")
        if assess.risks:
            lines.append("- **Identified Risks:**")
            for r in assess.risks:
                lines.append(f"  - [{r.severity} | {r.category}] {r.description} ({r.source})")

    lines.extend(["", "## Recommended Buyer Actions"])
    if brief.next_actions:
        for idx, act in enumerate(brief.next_actions, 1):
            lines.append(
                f"{idx}. [P{act.priority}] {act.action} -> *{act.target_view}* — {act.rationale}"
            )
    else:
        lines.append("No immediate follow-up actions identified.")

    lines.extend(
        [
            "",
            "## Governance & Human Approval Notice",
            f"- {brief.governance_notice}",
            "",
        ]
    )
    return "\n".join(lines)

