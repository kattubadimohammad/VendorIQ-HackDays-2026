"""
VendorIQ Deterministic Supplier Evaluation Engine.

Evaluates supplier profiles against buyer sourcing criteria using the five agreed
scoring dimensions:
- Industry relevance: 35%
- Geographic fit: 25%
- Company size fit: 20%
- Business signals: 10%
- Data completeness: 10%

Guarantees:
- Fully deterministic scoring logic.
- Missing data is never treated as proof of poor quality (assigned neutral baseline).
- Data completeness is scored independently in its own 10% dimension.
- Clear flags for insufficient evidence; never labels suppliers as 'verified' or 'approved'.
- Retains fine-grained provenance on every factor score.
"""

from typing import List, Dict, Any, Optional, Sequence, Union
import re
import uuid

from core.models import (
    SupplierProfile,
    SourcingCriteria,
    ScoringWeights,
    ScoringDimension,
    FactorScore,
    SupplierScore,
)
from core.provenance import ProvenanceClassification
from db.repository import VendorIQRepository


# Packaging-specific capability keyword taxonomy for deterministic relevance scoring
_PACKAGING_CAPABILITY_KEYWORDS = [
    "packaging", "containers", "films", "flexible packaging", "corrugated",
    "cartons", "molding", "bottles", "boxes", "bopp", "polypropylene",
    "pouches", "thermoforming", "tinplate", "extrusion", "laminates",
    "biodegradable", "compostable", "barrier films", "injection molded",
    "hdpe", "dinnerware", "foam", "paper packaging", "specialty films",
]

_PACKAGING_TARGET_HINTS = (
    "packag",
    "container",
    "film",
    "corrugat",
    "carton",
    "plastic",
    "paper",
    "barrier",
    "pouch",
    "bottle",
    "molding",
    "box",
)

_GENERIC_INDUSTRY_STOPWORDS = {
    "and", "for", "the", "with", "from", "into", "of", "in", "on",
    "manufacturing", "manufacturer", "manufacturers", "industry", "industries",
    "services", "service", "products", "product", "solutions", "systems", "company",
}


def _normalize_target_list(
    single_or_seq: Union[str, Sequence[str]],
    explicit_list: Optional[Sequence[str]],
    default: str,
) -> List[str]:
    """Normalize single string or list inputs into a deduplicated list of non-empty targets."""
    raw_items: Sequence[str]
    if explicit_list is not None:
        raw_items = explicit_list
    elif isinstance(single_or_seq, str):
        raw_items = [single_or_seq]
    else:
        raw_items = single_or_seq

    cleaned: List[str] = []
    seen: set[str] = set()
    for item in raw_items:
        val = str(item).strip()
        key = val.lower()
        if val and key not in seen:
            seen.add(key)
            cleaned.append(val)
    return cleaned or [default]


def _is_packaging_target(target: str) -> bool:
    t_lower = target.strip().lower()
    return any(hint in t_lower for hint in _PACKAGING_TARGET_HINTS)


def _extract_industry_tokens(text: str) -> List[str]:
    return [
        tok
        for tok in re.findall(r"[a-z0-9]+", text.lower())
        if len(tok) >= 4 and tok not in _GENERIC_INDUSTRY_STOPWORDS
    ]


class SupplierEvaluationEngine:
    """
    Deterministic scoring and evaluation engine for supplier profiles.
    """

    def __init__(
        self,
        repository: Optional[VendorIQRepository] = None,
        weights: Optional[ScoringWeights] = None,
    ):
        self.repository = repository or VendorIQRepository()
        self.weights = weights or ScoringWeights()

    def evaluate_supplier(
        self,
        supplier: SupplierProfile,
        target_industry: Union[str, Sequence[str]] = "Packaging and Containers Manufacturing",
        target_country: Union[str, Sequence[str]] = "India",
        target_industries: Optional[Sequence[str]] = None,
        target_geographies: Optional[Sequence[str]] = None,
    ) -> SupplierScore:
        """
        Evaluate an individual supplier deterministically across all five dimensions.
        Supports single-target strings or multi-value target_industries / target_geographies lists.
        """
        w = self.weights
        resolved_industries = _normalize_target_list(
            target_industry, target_industries, "Packaging and Containers Manufacturing"
        )
        resolved_geographies = _normalize_target_list(
            target_country, target_geographies, "India"
        )

        # 1. Industry Relevance (35%)
        f_industry = self._score_industry_relevance(
            supplier=supplier,
            target_industry=resolved_industries,
            weight=w.industry_relevance,
        )

        # 2. Geographic Fit (25%)
        f_geo = self._score_geographic_fit(
            supplier=supplier,
            target_country=resolved_geographies,
            weight=w.geographic_fit,
        )

        # 3. Company Size Fit (20%)
        f_size = self._score_company_size_fit(
            supplier=supplier,
            weight=w.company_size_fit,
        )

        # 4. Business Signals (10%)
        f_signals = self._score_business_signals(
            supplier=supplier,
            weight=w.business_signals,
        )

        # 5. Data Completeness (10%)
        f_completeness = self._score_data_completeness(
            supplier=supplier,
            weight=w.data_completeness,
        )

        factor_scores = {
            ScoringDimension.INDUSTRY_RELEVANCE: f_industry,
            ScoringDimension.GEOGRAPHIC_FIT: f_geo,
            ScoringDimension.COMPANY_SIZE_FIT: f_size,
            ScoringDimension.BUSINESS_SIGNALS: f_signals,
            ScoringDimension.DATA_COMPLETENESS: f_completeness,
        }

        completeness_pct = supplier.completeness_percentage()

        # Audit Summary Generation
        ind_label = ", ".join(resolved_industries)
        geo_label = ", ".join(resolved_geographies)
        summary = (
            f"Candidate evaluation for {supplier.company_name} ({supplier.domain}). "
            f"Evaluated against target criteria ({ind_label}; {geo_label}). "
            f"EVIDENCE LEVEL: UNVERIFIED_SELF_REPORTED (Crustdata company discovery). "
            f"STATUS: EVALUATED_CANDIDATE (Not verified/approved; technical & compliance audit required before RFP)."
        )

        return SupplierScore.compute(
            supplier_id=supplier.supplier_id,
            company_name=supplier.company_name,
            factor_scores=factor_scores,
            data_completeness_percentage=completeness_pct,
            summary=summary,
            weights_used=self.weights,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )

    def evaluate_and_rank_batch(
        self,
        suppliers: List[SupplierProfile],
        target_industry: Union[str, Sequence[str]] = "Packaging and Containers Manufacturing",
        target_country: Union[str, Sequence[str]] = "India",
        persist_to_db: bool = False,
        brief_id: Optional[str] = None,
        target_industries: Optional[Sequence[str]] = None,
        target_geographies: Optional[Sequence[str]] = None,
    ) -> List[SupplierScore]:
        """
        Evaluate a batch of suppliers, rank by total score descending, and optionally
        persist scoring run and scorecards to SQLite.
        """
        resolved_industries = _normalize_target_list(
            target_industry, target_industries, "Packaging and Containers Manufacturing"
        )
        resolved_geographies = _normalize_target_list(
            target_country, target_geographies, "India"
        )

        scorecards: List[SupplierScore] = []
        for s in suppliers:
            scorecard = self.evaluate_supplier(
                supplier=s,
                target_industries=resolved_industries,
                target_geographies=resolved_geographies,
            )
            scorecards.append(scorecard)

        # Rank deterministically by total_score descending, then company_name
        scorecards.sort(key=lambda sc: (-sc.total_score, sc.company_name))

        if persist_to_db and brief_id:
            run_id = self.repository.create_scoring_run(
                brief_id=brief_id,
                weights=self.weights,
                notes="Phase 6 Deterministic Supplier Scoring Run",
            )
            for sc in scorecards:
                self.repository.create_evaluation(run_id=run_id, score=sc)

        return scorecards

    # -------------------------------------------------------------------------
    # Individual Dimension Scoring Methods (Deterministic)
    # -------------------------------------------------------------------------

    def _score_industry_relevance(
        self,
        supplier: SupplierProfile,
        target_industry: Union[str, Sequence[str]],
        weight: float,
    ) -> FactorScore:
        """
        Score industry relevance (35%) across one or more target industries.
        Preserves exact packaging taxonomy scoring while matching all configured
        target_industries in both company industry tags and description.
        Missing descriptions without matched industry tags receive neutral baseline 50.0.
        """
        targets = _normalize_target_list(
            target_industry, None, "Packaging and Containers Manufacturing"
        )
        desc = supplier.description or ""
        desc_lower = desc.lower()
        supp_inds_lower = [i.strip().lower() for i in supplier.industries if i and i.strip()]

        direct_matches: List[str] = []
        token_matched_targets: List[str] = []
        for t in targets:
            tl = t.lower()
            if (
                tl in supp_inds_lower
                or any(tl in si or si in tl for si in supp_inds_lower)
                or (tl in desc_lower if desc_lower.strip() else False)
            ):
                direct_matches.append(t)
                continue

            t_tokens = _extract_industry_tokens(t)
            if t_tokens:
                searchable = " ".join(supp_inds_lower) + " " + desc_lower
                if any(tok in searchable for tok in t_tokens):
                    token_matched_targets.append(t)

        if not desc.strip() and not direct_matches and not token_matched_targets:
            return FactorScore.missing_data_neutral(
                dimension=ScoringDimension.INDUSTRY_RELEVANCE,
                weight=weight,
                reasoning=(
                    "Neutral baseline score (50.0/100) applied: Company description is missing. "
                    "Missing data is not treated as poor supplier capability. Sample audit required."
                ),
            )

        confidence = 0.75
        has_packaging_target = any(_is_packaging_target(t) for t in targets)
        matched_keywords = (
            [kw for kw in _PACKAGING_CAPABILITY_KEYWORDS if kw in desc_lower]
            if has_packaging_target
            else []
        )
        match_count = len(matched_keywords)

        # Evaluate non-packaging targets or multi-target matches fairly without altering
        # historical packaging-only keyword scores.
        non_packaging_direct = [t for t in direct_matches if not _is_packaging_target(t)]
        if non_packaging_direct or (not has_packaging_target and direct_matches):
            # Confirm across both industry tags and description when available -> 95.0, else 85.0
            in_tags = any(
                t.lower() in supp_inds_lower or any(t.lower() in si for si in supp_inds_lower)
                for t in direct_matches
            )
            in_desc = any(t.lower() in desc_lower for t in direct_matches)
            score = 95.0 if (in_tags and in_desc) else 85.0
            tier = "High" if score >= 90.0 else "Strong"
            matched_str = ", ".join(direct_matches)
            reasoning = (
                f"{tier} preliminary screening alignment ({score:.0f}/100) with target industry "
                f"criteria ({matched_str}). Self-reported Crustdata profile/industries (NOT verified supplier capability); "
                f"INSUFFICIENT EVIDENCE: Independent manufacturing facility inspection required."
            )
        elif has_packaging_target and match_count > 0:
            if match_count >= 5:
                score = 95.0
                tier = "High"
            elif match_count >= 3:
                score = 85.0
                tier = "Strong"
            else:
                score = 75.0
                tier = "Moderate"

            has_non_default_direct = any(
                t.lower() != "packaging and containers manufacturing" for t in direct_matches
            )
            if has_non_default_direct and score < 85.0:
                score = 85.0
                tier = "Strong"

            reasoning = (
                f"{tier} packaging industry alignment ({score:.0f}/100). Matched {match_count} capability keywords "
                f"({', '.join(matched_keywords[:4])}) in self-reported Crustdata company overview. "
                f"INSUFFICIENT EVIDENCE: Independent manufacturing facility inspection required."
            )
        elif direct_matches:
            score = 85.0
            tier = "Strong"
            reasoning = (
                f"{tier} preliminary screening alignment ({score:.0f}/100) matching {', '.join(direct_matches)} "
                f"against brief target criteria ({', '.join(targets)}; NOT verified supplier capability). "
                f"INSUFFICIENT EVIDENCE: Independent manufacturing facility inspection required."
            )
        elif token_matched_targets and not has_packaging_target:
            score = 75.0
            confidence = 0.55
            reasoning = (
                f"Preliminary screening indicator only ({score:.0f}/100) via broad industry-token match for "
                f"{', '.join(token_matched_targets)} in unverified self-reported text — NOT verified supplier capability. "
                f"INSUFFICIENT EVIDENCE: Independent technical & manufacturing facility inspection required."
            )
        else:
            score = 60.0
            tier = "General"
            reasoning = (
                f"{tier} packaging industry alignment ({score:.0f}/100). Matched 0 capability keywords "
                f"for target criteria ({', '.join(targets)}) in self-reported Crustdata overview. "
                f"INSUFFICIENT EVIDENCE: Independent manufacturing facility inspection required."
            )

        return FactorScore(
            dimension=ScoringDimension.INDUSTRY_RELEVANCE,
            score=score,
            weight=weight,
            reasoning=reasoning,
            evidence_sources=["Crustdata basic_info.description (Self-Reported)"],
            is_missing_data=False,
            confidence=confidence,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )

    def _score_geographic_fit(
        self,
        supplier: SupplierProfile,
        target_country: Union[str, Sequence[str]],
        weight: float,
    ) -> FactorScore:
        """
        Score geographic fit (25%) across all configured target geographies.
        Matches any target country in headquarters_country or company description.
        """
        targets = _normalize_target_list(target_country, None, "India")
        targets_lower = [t.lower() for t in targets]
        target_label = ", ".join(targets)
        country_lower = supplier.headquarters_country.strip().lower()
        desc_lower = (supplier.description or "").lower()

        matched_target = next((t for t in targets if country_lower == t.lower()), None)
        if matched_target is None:
            matched_target = next((t for t in targets if t.lower() in desc_lower), None)

        # Preserve historical India Unknown fallback only when India is an active target
        is_country_match = matched_target is not None or (
            supplier.headquarters_country == "Unknown" and "india" in targets_lower
        )

        has_city = bool(supplier.headquarters_city and supplier.headquarters_city.strip())

        if is_country_match and has_city:
            score = 95.0
            matched_display = matched_target or target_label
            reasoning = (
                f"High geographic fit ({score:.0f}/100): Confirmed presence in {matched_display} "
                f"(target: {target_label}) with city headquarters ({supplier.headquarters_city})."
            )
            is_missing = False
        elif is_country_match:
            score = 75.0
            matched_display = matched_target or target_label
            reasoning = (
                f"Moderate geographic fit ({score:.0f}/100): Sourced under {matched_display} "
                f"(target: {target_label}) discovery filter. "
                f"City-level facility address is unverified in basic discovery tier; on-site audit required."
            )
            is_missing = True
        else:
            score = 50.0
            reasoning = (
                f"Neutral baseline score ({score:.0f}/100): Headquarters location ({supplier.headquarters_country}) "
                f"differs from target ({target_label}) or is unconfirmed."
            )
            is_missing = True

        return FactorScore(
            dimension=ScoringDimension.GEOGRAPHIC_FIT,
            score=score,
            weight=weight,
            reasoning=reasoning,
            evidence_sources=["Crustdata locations discovery index"],
            is_missing_data=is_missing,
            confidence=0.70 if not is_missing else 0.50,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )

    def _score_company_size_fit(
        self,
        supplier: SupplierProfile,
        weight: float,
    ) -> FactorScore:
        """
        Score company size fit (20%).
        Maps employee ranges deterministically to production readiness tiers.
        """
        emp_range = (supplier.employee_range or "").strip()

        # Deterministic size mapping table
        size_scoring_table = {
            "201-500": (90.0, "Optimal mid-to-large capacity; balanced volume capability and operational agility"),
            "51-200": (85.0, "Established mid-market manufacturer with flexible production runs"),
            "501-1000": (85.0, "Large-scale industrial production capacity with multi-line capabilities"),
            "1001-5000": (80.0, "Major enterprise manufacturer; high capacity but potential high minimum order quantities"),
            "5001-10000": (75.0, "Conglomerate scale; high volume capabilities, potentially rigid procurement procedures"),
            "11-50": (65.0, "Small-scale manufacturer; suitable for specialized or localized batches"),
            "2-10": (45.0, "Micro-scale enterprise; potential capacity and scaling constraints for volume demand"),
        }

        if emp_range in size_scoring_table:
            score, explanation = size_scoring_table[emp_range]
            reasoning = f"Employee headcount range '{emp_range}': {explanation}."
            is_missing = False
        elif supplier.employee_count:
            count = supplier.employee_count
            if 200 <= count <= 500:
                score = 90.0
            elif 50 <= count < 200 or 500 < count <= 1000:
                score = 85.0
            elif count > 1000:
                score = 80.0
            else:
                score = 60.0
            reasoning = f"Reported headcount of {count} employees."
            is_missing = False
        else:
            return FactorScore.missing_data_neutral(
                dimension=ScoringDimension.COMPANY_SIZE_FIT,
                weight=weight,
                reasoning=(
                    "Neutral baseline score (50.0/100) applied: Employee size range is not provided. "
                    "Missing data is not penalized as poor quality."
                ),
            )

        return FactorScore(
            dimension=ScoringDimension.COMPANY_SIZE_FIT,
            score=score,
            weight=weight,
            reasoning=reasoning,
            evidence_sources=["Crustdata basic_info.employee_count_range"],
            is_missing_data=is_missing,
            confidence=0.80,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )

    def _score_business_signals(
        self,
        supplier: SupplierProfile,
        weight: float,
    ) -> FactorScore:
        """
        Score business signals (10%).
        Evaluates verifiable business maturity indicators (public market listings, patents, multi-facility footprint).
        Missing signals receive neutral baseline (50.0) without penalty.
        """
        desc = (supplier.description or "").lower()
        signals: List[str] = []

        if any(term in desc for term in ["bse", "nse", "mumbai stock exchange", "listed on"]):
            signals.append("Publicly listed entity (BSE/NSE)")
        if any(term in desc for term in ["patent", "patented", "intellectual property"]):
            signals.append("Proprietary patent portfolio mentioned")
        if any(term in desc for term in ["facilities in", "manufacturing sites", "plants across", "state of the art"]):
            signals.append("Multi-facility manufacturing footprint")
        if any(term in desc for term in ["export", "global leader", "market leader", "largest producer"]):
            signals.append("Established market leadership / export orientation")

        if len(signals) >= 3:
            score = 85.0
        elif len(signals) >= 2:
            score = 75.0
        elif len(signals) == 1:
            score = 65.0
        else:
            # Baseline neutral score
            score = 50.0

        if signals:
            reasoning = (
                f"Business maturity indicators ({score:.0f}/100): Detected {', '.join(signals)}. "
                f"NOTE: Claims derived from company overview text; financial audit required."
            )
        else:
            reasoning = (
                f"Neutral baseline score (50.0/100): No explicit maturity signals found in basic discovery overview. "
                f"Absence of mentions is not penalized as poor supplier quality."
            )

        return FactorScore(
            dimension=ScoringDimension.BUSINESS_SIGNALS,
            score=score,
            weight=weight,
            reasoning=reasoning,
            evidence_sources=["Crustdata company overview signals"],
            is_missing_data=(len(signals) == 0),
            confidence=0.65,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )

    def _score_data_completeness(
        self,
        supplier: SupplierProfile,
        weight: float,
    ) -> FactorScore:
        """
        Score data completeness (10%).
        Directly measures the percentage of populated company attributes.
        Isolates missing data penalties to this dimension alone.
        """
        pct = supplier.completeness_percentage()
        # Scale completeness directly to 0-100 score
        score = round(pct, 1)

        reasoning = (
            f"Profile data completeness score: {score:.1f}/100 based on populated attributes. "
            f"Evaluates presence of company name, domain, description, size, location, and signals."
        )

        return FactorScore(
            dimension=ScoringDimension.DATA_COMPLETENESS,
            score=score,
            weight=weight,
            reasoning=reasoning,
            evidence_sources=["VendorIQ Data Completeness Metric"],
            is_missing_data=False,
            confidence=1.0,
            provenance=ProvenanceClassification.AI_ASSESSMENT,
        )
