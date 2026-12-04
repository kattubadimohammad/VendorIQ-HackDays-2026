"""Regression tests for missing supplier quotation fields."""

from core.models import Incoterm, QuotationCommercialData


def test_manual_quotation_can_preserve_unprovided_commercial_fields():
    quote = QuotationCommercialData(
        quoted_currency="USD",
        quoted_unit_price=1.52,
        quoted_quantity=None,
        min_order_quantity=None,
        lead_time_weeks=None,
        payment_terms=None,
        incoterms=Incoterm.FOB,
        freight_charges=None,
        taxes_and_duties=None,
    )

    assert quote.quoted_quantity is None
    assert quote.min_order_quantity is None
    assert quote.lead_time_weeks is None
    assert quote.payment_terms is None
    assert quote.freight_charges is None
    assert quote.taxes_and_duties is None


def test_missing_quantity_keeps_landed_cost_incomplete():
    quote = QuotationCommercialData(
        quoted_currency="USD",
        quoted_unit_price=1.52,
        quoted_quantity=None,
        min_order_quantity=None,
        lead_time_weeks=None,
        payment_terms=None,
        incoterms=Incoterm.FOB,
        freight_charges=0.0,
        taxes_and_duties=0.0,
    )

    quote.calculate_landed_cost(target_currency="USD")

    assert quote.are_cost_inputs_complete is False
    assert quote.estimated_landed_unit_cost_target_curr is None
    assert "Quoted quantity" in quote.landed_cost_explanation
