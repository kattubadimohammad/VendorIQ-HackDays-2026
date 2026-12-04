"""Safe, opt-in synthetic database bootstrap for hosted VendorIQ demos."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.models import (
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
    ScoringWeights,
    SourcingBrief,
    SourcingCriteria,
    SupplierProfile,
    SupplierQuotation,
)
from db.repository import VendorIQRepository
from ui.data_service import DashboardDataService


DEMO_BRIEF_ID = "BRIEF-SYNTHETIC-PACKAGING-01"
DEMO_SUPPLIER_IDS = {
    "DEMO-SYNTH-ALPHA",
    "DEMO-SYNTH-BETA",
    "DEMO-SYNTH-GAMMA",
}

# Deterministic, fictional records based on demo_data/quotation_scenario.csv.
# Freight and duties intentionally remain unknown; no landed-cost values are invented.
DEMO_QUOTATIONS = (
    {
        "alias": "ALPHA",
        "supplier_id": "DEMO-SYNTH-ALPHA",
        "company": "Alpha Barrier Films (Synthetic)",
        "domain": "alpha-barrier-films.example",
        "city": "Pune",
        "currency": "USD",
        "price": 1.52,
        "quantity": 50000,
        "moq": 10000,
        "lead": 4,
        "incoterm": Incoterm.FOB,
        "payment": "Net 30",
        "otr": "0.8",
        "wvtr": "0.6",
        "status": QuotationStatus.UNDER_REVIEW,
        "meets_limit": True,
        "notes": "Synthetic supplier-declared OTR 0.8 cc/m2/day is within the brief limit of 1.0; TDS and independent lab evidence are missing.",
    },
    {
        "alias": "BETA",
        "supplier_id": "DEMO-SYNTH-BETA",
        "company": "Beta Green Packaging (Synthetic)",
        "domain": "beta-green-packaging.example",
        "city": "Surat",
        "currency": "USD",
        "price": 1.28,
        "quantity": 50000,
        "moq": 10000,
        "lead": 3,
        "incoterm": Incoterm.FOB,
        "payment": "Net 30",
        "otr": "1.6",
        "wvtr": "1.2",
        "status": QuotationStatus.REJECTED,
        "meets_limit": False,
        "notes": "Synthetic scenario rejection: supplier-declared OTR 1.6 cc/m2/day exceeds the mandatory brief limit of 1.0. Low price cannot offset the technical failure. TDS and independent lab evidence are missing.",
    },
    {
        "alias": "GAMMA",
        "supplier_id": "DEMO-SYNTH-GAMMA",
        "company": "Gamma Flexible Films (Synthetic)",
        "domain": "gamma-flexible-films.example",
        "city": "Mumbai",
        "currency": "INR",
        "price": 139.00,
        "quantity": 50000,
        "moq": 15000,
        "lead": 5,
        "incoterm": Incoterm.EXW,
        "payment": "50 percent advance balance before dispatch",
        "otr": "0.9",
        "wvtr": "0.8",
        "status": QuotationStatus.UNDER_REVIEW,
        "meets_limit": True,
        "notes": "Synthetic supplier-declared OTR 0.9 cc/m2/day is within the brief limit of 1.0; TDS, independent lab evidence, freight and duties are missing.",
    },
)


def _seed_demo_quotations(repo: VendorIQRepository) -> bool:
    """Restore the documented three-supplier scenario only into an empty quote/RFQ set.

    Existing quotation or RFQ history is never overwritten or supplemented.
    """
    existing_quotes = repo.list_quotations_for_brief(DEMO_BRIEF_ID, latest_only=False)
    existing_rfqs = repo.list_supplier_rfqs(brief_id=DEMO_BRIEF_ID)
    if existing_quotes or existing_rfqs:
        return False

    now = datetime.now(timezone.utc)
    for item in DEMO_QUOTATIONS:
        rfq_id = f"RFQ-DEMO-{item['alias']}-001"
        quote_id = f"QUOTE-DEMO-{item['alias']}-001"
        rfq = RFQDocumentRecord(
            rfq_id=rfq_id,
            brief_id=DEMO_BRIEF_ID,
            supplier_id=item["supplier_id"],
            title=f"Synthetic demo RFQ - {item['company']}",
            status=RFQStatus.DRAFT,
            buyer_info=RFQBuyerInfo(
                buyer_organization="VendorIQ Synthetic Demo",
                rfq_reference=rfq_id,
                response_deadline=now + timedelta(days=30),
                contact_person="Synthetic Demo Buyer",
            ),
            supplier=RFQSupplierTarget(
                supplier_id=item["supplier_id"],
                company_name=item["company"],
                domain=item["domain"],
                headquarters=f"{item['city']}, India",
                missing_evidence_requests=[
                    "Authentic Technical Data Sheet (TDS)",
                    "Independent OTR test report with test conditions",
                    "Freight and duties/taxes breakdown",
                ],
            ),
            product_requirements=RFQProductRequirements(
                category="Flexible Barrier Packaging",
                description="Synthetic demonstration scenario; not a real procurement request.",
                technical_specifications=[
                    "Mandatory OTR <= 1.0 cc/m2/day",
                    "Structure: 12u PET / 15u Met-BOPP / 50u PE",
                    "Total thickness: 77 microns",
                    "ASTM D3985 and ASTM F1249 cited by supplier; evidence not independently verified",
                ],
                expected_quantity="50,000 units",
            ),
            commercial_requirements=RFQCommercialRequirements(
                currency=item["currency"],
                min_order_quantity=item["moq"],
                production_lead_time_weeks=item["lead"],
                payment_terms=item["payment"],
                incoterms=item["incoterm"].value,
                quotation_validity_days=60,
            ),
            requested_documents=[
                "Authentic Technical Data Sheet (TDS)",
                "Independent OTR and WVTR laboratory reports",
                "Freight and duties/taxes breakdown",
            ],
        )
        repo.create_supplier_rfq(rfq)

        quotation = SupplierQuotation(
            quotation_id=quote_id,
            rfq_id=rfq_id,
            supplier_id=item["supplier_id"],
            brief_id=DEMO_BRIEF_ID,
            company_name=item["company"],
            version=1,
            status=item["status"],
            submission_date=now,
            file_type="MANUAL",
            commercial=QuotationCommercialData(
                quoted_currency=item["currency"],
                quoted_unit_price=item["price"],
                quoted_quantity=item["quantity"],
                min_order_quantity=item["moq"],
                lead_time_weeks=item["lead"],
                payment_terms=item["payment"],
                incoterms=item["incoterm"],
                freight_charges=None,
                taxes_and_duties=None,
                is_freight_included=False,
                is_tax_included=False,
                are_cost_inputs_complete=False,
                landed_cost_explanation="Synthetic demo: freight and duties/taxes were not provided; landed cost remains incomplete.",
            ),
            compliance=QuotationTechnicalCompliance(
                product_category="Flexible Barrier Packaging",
                structure_description="12u PET / 15u Met-BOPP / 50u PE",
                thickness_microns=77.0,
                otr_value=item["otr"],
                wvtr_value=item["wvtr"],
                test_standards_cited=["ASTM D3985", "ASTM F1249"],
                has_tds_document=False,
                mandatory_requirements_met=item["meets_limit"],
                disqualification_reasons=(
                    ["Supplier-declared OTR 1.6 cc/m2/day exceeds mandatory maximum 1.0 cc/m2/day."]
                    if not item["meets_limit"] else []
                ),
                compliance_notes=item["notes"],
            ),
            reviewer_notes=item["notes"],
        )
        repo.create_quotation(quotation)
    return True


def ensure_cloud_demo_database(db_path: str) -> str:
    """Create the synthetic demo dataset once; never overwrite populated data.

    Returns "created" when this call seeds the database and "exists" when the
    exact expected synthetic supplier/brief set is already present. Any other
    populated database is rejected so this helper cannot mix demo and real data.
    """
    target = Path(db_path).expanduser().resolve()
    if target.name.lower() == "vendoriq.sqlite":
        raise RuntimeError("Cloud demo bootstrap refuses the production database filename.")
    target.parent.mkdir(parents=True, exist_ok=True)

    repo = VendorIQRepository(db_path=str(target))
    repo.initialize()

    existing_suppliers = repo.list_suppliers()
    existing_briefs = repo.list_briefs()
    if existing_suppliers or existing_briefs:
        supplier_ids = {supplier.supplier_id for supplier in existing_suppliers}
        brief_ids = {brief.brief_id for brief in existing_briefs}
        if supplier_ids == DEMO_SUPPLIER_IDS and DEMO_BRIEF_ID in brief_ids:
            quotes_seeded = _seed_demo_quotations(repo)
            return "quotes_seeded" if quotes_seeded else "exists"
        raise RuntimeError(
            "Cloud demo database is already populated with an unexpected dataset; "
            "refusing to add or overwrite records."
        )

    brief = SourcingBrief(
        brief_id=DEMO_BRIEF_ID,
        title="Synthetic Flexible Barrier Packaging Sourcing",
        buyer_organization="VendorIQ Synthetic Demo",
        description=(
            "Synthetic demonstration brief for flexible barrier packaging suppliers "
            "in India. Mandatory technical requirement: OTR <= 1.0 cc/m2/day. "
            "This dataset is fictional and is not a real procurement request."
        ),
        criteria=SourcingCriteria(
            target_industries=["Packaging and Containers Manufacturing"],
            target_geographies=["India"],
            weights=ScoringWeights(
                industry_relevance=0.35,
                geographic_fit=0.25,
                company_size_fit=0.20,
                business_signals=0.10,
                data_completeness=0.10,
            ),
        ),
    )
    suppliers = [
        SupplierProfile(
            supplier_id="DEMO-SYNTH-ALPHA",
            company_name="Alpha Barrier Films (Synthetic)",
            domain="alpha-barrier-films.example",
            description=(
                "Fictional synthetic manufacturer profile for flexible packaging, "
                "barrier films, BOPP specialty films, and laminated pouches."
            ),
            headquarters_country="India",
            headquarters_city="Pune",
            employee_range="201-500",
            industries=["Packaging and Containers Manufacturing"],
            is_synthetic=True,
        ),
        SupplierProfile(
            supplier_id="DEMO-SYNTH-BETA",
            company_name="Beta Green Packaging (Synthetic)",
            domain="beta-green-packaging.example",
            description=(
                "Fictional synthetic manufacturer profile for sustainable packaging "
                "containers and cartons. No barrier-film capability is asserted."
            ),
            headquarters_country="India",
            headquarters_city="Surat",
            employee_range="51-200",
            industries=["Packaging and Containers Manufacturing"],
            is_synthetic=True,
        ),
        SupplierProfile(
            supplier_id="DEMO-SYNTH-GAMMA",
            company_name="Gamma Flexible Films (Synthetic)",
            domain="gamma-flexible-films.example",
            description=(
                "Fictional synthetic producer profile for flexible packaging films "
                "and laminated rolls. No certifications are asserted."
            ),
            headquarters_country="India",
            headquarters_city="Mumbai",
            employee_range="51-200",
            industries=["Packaging and Containers Manufacturing"],
            is_synthetic=True,
        ),
    ]

    repo.create_brief(brief)
    for supplier in suppliers:
        repo.create_supplier(supplier)

    service = DashboardDataService(repository=repo)
    service.reevaluate_suppliers(
        brief_id=brief.brief_id,
        weights=brief.criteria.weights,
        notes="Synthetic demo seed evaluation; not a real supplier qualification.",
    )
    _seed_demo_quotations(repo)
    return "created"
