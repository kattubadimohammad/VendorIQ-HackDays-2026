"""
Phase 2 Regression Tests: Empty-Supplier UI Resilience Across Dashboard Views.

Verifies:
1. Evidence & Trust renders cleanly with suppliers=[] without KeyError or traceback.
2. Quotations & Analysis renders cleanly with suppliers=[] without KeyError/NoneType errors.
3. All nine Streamlit dashboard navigation views work cleanly on an empty database.
4. Seeded synthetic demo database remains intact and all nine views render cleanly on it.
"""

from pathlib import Path
from unittest.mock import patch

from streamlit.testing.v1 import AppTest

from cloud_demo import ensure_cloud_demo_database
from core.models import SourcingBrief, SourcingCriteria
from db.repository import VendorIQRepository
from ui.data_service import DashboardDataService
from ui.views.evidence_view import render_evidence_view
from ui.views.quotation_view import render_quotation_view


EXPECTED_NAV_VIEWS = [
    "📊 Executive Overview",
    "📋 Sourcing Brief",
    "🔍 Supplier Discovery",
    "🏆 Supplier Evaluation",
    "🛡️ Evidence & Trust",
    "⚖️ Supplier Comparison",
    "🤖 AI Sourcing Copilot",
    "📝 RFQ Preparation",
    "💰 Quotations & Analysis",
]


class TestEmptySupplierViewResilience:
    """Direct view-level and service-level checks when zero suppliers exist."""

    def test_evidence_and_trust_handles_empty_suppliers_without_error(self, tmp_path):
        db_path = str(tmp_path / "empty_evidence.sqlite")
        repo = VendorIQRepository(db_path=db_path)
        repo.initialize()
        service = DashboardDataService(repository=repo)

        info_messages = []
        with (
            patch("ui.views.evidence_view.render_view_header"),
            patch("ui.views.evidence_view.render_next_step_guidance") as mock_guidance,
            patch("ui.views.evidence_view.st.info", side_effect=lambda msg, **_: info_messages.append(msg)),
        ):
            render_evidence_view(suppliers=[], evaluations=[], service=service)

        assert any("No supplier profiles are available yet" in msg for msg in info_messages)
        assert mock_guidance.called

        matrix = service.get_evidence_service().get_multi_supplier_coverage_matrix(suppliers=[])
        assert matrix["total_suppliers"] == 0
        assert matrix["supplier_rows"] == []

    def test_quotations_and_analysis_handles_empty_suppliers_without_error(self, tmp_path):
        db_path = str(tmp_path / "empty_quotations.sqlite")
        repo = VendorIQRepository(db_path=db_path)
        repo.initialize()
        service = DashboardDataService(repository=repo)

        brief = SourcingBrief(
            brief_id="BRIEF-EMPTY-QUOT-01",
            title="Synthetic Packaging Brief",
            buyer_organization="Synthetic Buyer Org",
            description="Mandatory OTR < 1.0 cc/m2/day packaging sourcing test.",
            criteria=SourcingCriteria(
                target_industries=["Flexible Packaging"],
                target_geographies=["India"],
            ),
        )

        info_messages = []
        with (
            patch("ui.views.quotation_view.render_view_header"),
            patch("ui.views.quotation_view.render_next_step_guidance") as mock_guidance,
            patch("ui.views.quotation_view.st.info", side_effect=lambda msg, **_: info_messages.append(msg)),
        ):
            render_quotation_view(service=service, brief=brief, suppliers=[])

        assert any("Procurement Governance Safeguard" in msg for msg in info_messages)
        assert any("No supplier profiles are available yet" in msg for msg in info_messages)
        assert mock_guidance.called


class TestAllNineViewsEmptyAndSeededNavigation:
    """End-to-end Streamlit AppTest verification across all 9 dashboard views."""

    def test_all_nine_views_render_cleanly_with_empty_suppliers(self, tmp_path, monkeypatch):
        empty_db = tmp_path / "empty_dashboard.sqlite"
        repo = VendorIQRepository(db_path=str(empty_db))
        repo.initialize()

        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.setenv("APP_MODE", "OFFLINE")
        monkeypatch.setenv("VENDORIQ_DB_PATH", str(empty_db))

        app_file = str(Path(__file__).resolve().parents[1] / "app.py")
        at = AppTest.from_file(app_file, default_timeout=30)
        at.run()
        assert len(at.exception) == 0

        nav_radio = at.sidebar.radio[0]
        assert list(nav_radio.options) == EXPECTED_NAV_VIEWS

        view_infos = {}
        for view_name in EXPECTED_NAV_VIEWS:
            nav_radio.set_value(view_name).run()
            assert len(at.exception) == 0, f"View {view_name} raised exception: {[e.value for e in at.exception]}"
            assert len(at.error) == 0, f"View {view_name} displayed error: {[e.value for e in at.error]}"
            view_infos[view_name] = [item.value for item in at.info]

        assert any("No supplier profiles are available yet" in msg for msg in view_infos["🛡️ Evidence & Trust"])
        assert any("No supplier profiles are available yet" in msg for msg in view_infos["💰 Quotations & Analysis"])

    def test_all_nine_views_render_cleanly_with_seeded_cloud_demo(self, tmp_path, monkeypatch):
        demo_db = tmp_path / "seeded_dashboard.sqlite"
        assert ensure_cloud_demo_database(str(demo_db)) == "created"

        monkeypatch.setenv("HOME", str(tmp_path))
        monkeypatch.setenv("USERPROFILE", str(tmp_path))
        monkeypatch.setenv("APP_MODE", "OFFLINE")
        monkeypatch.setenv("VENDORIQ_DB_PATH", str(demo_db))

        app_file = str(Path(__file__).resolve().parents[1] / "app.py")
        at = AppTest.from_file(app_file, default_timeout=30)
        at.run()
        assert len(at.exception) == 0

        nav_radio = at.sidebar.radio[0]
        for view_name in EXPECTED_NAV_VIEWS:
            nav_radio.set_value(view_name).run()
            assert len(at.exception) == 0, f"View {view_name} raised exception: {[e.value for e in at.exception]}"
            unexpected_errors = [
                e.value for e in at.error
                if any(tok in e.value for tok in ("KeyError", "Traceback", "AttributeError", "TypeError"))
            ]
            assert not unexpected_errors, f"View {view_name} displayed runtime error: {unexpected_errors}"
