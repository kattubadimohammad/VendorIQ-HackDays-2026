"""Safe, opt-in synthetic database bootstrap for hosted VendorIQ demos."""
from __future__ import annotations

from pathlib import Path

from core.models import (
    ScoringWeights,
    SourcingBrief,
    SourcingCriteria,
    SupplierProfile,
)
from db.repository import VendorIQRepository
from ui.data_service import DashboardDataService


DEMO_BRIEF_ID = "BRIEF-SYNTHETIC-PACKAGING-01"
DEMO_SUPPLIER_IDS = {
    "DEMO-SYNTH-ALPHA",
    "DEMO-SYNTH-BETA",
    "DEMO-SYNTH-GAMMA",
}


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
            return "exists"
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
    return "created"
