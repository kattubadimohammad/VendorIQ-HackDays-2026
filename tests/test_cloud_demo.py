from __future__ import annotations

import pytest

from cloud_demo import ensure_cloud_demo_database
from db.repository import VendorIQRepository


def test_cloud_demo_bootstrap_creates_synthetic_dataset_once(tmp_path):
    database = tmp_path / "vendoriq_cloud_demo.sqlite"

    assert ensure_cloud_demo_database(str(database)) == "created"

    repository = VendorIQRepository(db_path=str(database))
    repository.initialize()
    suppliers = repository.list_suppliers()
    briefs = repository.list_briefs()

    assert len(suppliers) == 3
    assert {supplier.supplier_id for supplier in suppliers} == {
        "DEMO-SYNTH-ALPHA",
        "DEMO-SYNTH-BETA",
        "DEMO-SYNTH-GAMMA",
    }
    assert len(briefs) == 1
    assert briefs[0].brief_id == "BRIEF-SYNTHETIC-PACKAGING-01"

    # Streamlit reruns must not duplicate or overwrite the synthetic records.
    assert ensure_cloud_demo_database(str(database)) == "exists"
    assert len(repository.list_suppliers()) == 3
    assert len(repository.list_briefs()) == 1


def test_cloud_demo_bootstrap_refuses_production_database_name(tmp_path):
    database = tmp_path / "vendoriq.sqlite"

    with pytest.raises(RuntimeError, match="refuses the production database filename"):
        ensure_cloud_demo_database(str(database))
