from __future__ import annotations

import pytest

from cloud_demo import ensure_cloud_demo_database
from db.repository import VendorIQRepository
from core.models import QuotationStatus


def test_cloud_demo_bootstrap_creates_synthetic_dataset_once(tmp_path):
    database = tmp_path / "vendoriq_cloud_demo.sqlite"

    assert ensure_cloud_demo_database(str(database)) == "created"

    repository = VendorIQRepository(db_path=str(database))
    repository.initialize()
    suppliers = repository.list_suppliers()
    briefs = repository.list_briefs()
    quotations = repository.list_quotations_for_brief(
        "BRIEF-SYNTHETIC-PACKAGING-01", latest_only=False
    )
    rfqs = repository.list_supplier_rfqs(brief_id="BRIEF-SYNTHETIC-PACKAGING-01")

    assert len(suppliers) == 3
    assert {supplier.supplier_id for supplier in suppliers} == {
        "DEMO-SYNTH-ALPHA",
        "DEMO-SYNTH-BETA",
        "DEMO-SYNTH-GAMMA",
    }
    assert len(briefs) == 1
    assert briefs[0].brief_id == "BRIEF-SYNTHETIC-PACKAGING-01"
    assert len(rfqs) == 3
    assert len(quotations) == 3

    by_supplier = {quote.supplier_id: quote for quote in quotations}
    assert by_supplier["DEMO-SYNTH-ALPHA"].compliance.otr_value == "0.8"
    assert by_supplier["DEMO-SYNTH-BETA"].compliance.otr_value == "1.6"
    assert by_supplier["DEMO-SYNTH-BETA"].status == QuotationStatus.REJECTED
    assert by_supplier["DEMO-SYNTH-GAMMA"].compliance.otr_value == "0.9"
    for quote in quotations:
        assert quote.commercial.freight_charges is None
        assert quote.commercial.taxes_and_duties is None
        assert quote.commercial.are_cost_inputs_complete is False
        assert quote.compliance.has_tds_document is False

    # Streamlit reruns must not duplicate or overwrite the synthetic records.
    assert ensure_cloud_demo_database(str(database)) == "exists"
    assert len(repository.list_suppliers()) == 3
    assert len(repository.list_briefs()) == 1
    assert len(repository.list_quotations_for_brief(
        "BRIEF-SYNTHETIC-PACKAGING-01", latest_only=False
    )) == 3


def test_cloud_demo_bootstrap_refuses_production_database_name(tmp_path):
    database = tmp_path / "vendoriq.sqlite"

    with pytest.raises(RuntimeError, match="refuses the production database filename"):
        ensure_cloud_demo_database(str(database))
