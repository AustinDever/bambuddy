"""Offline analytics arithmetic tests."""
from types import SimpleNamespace

from backend.app.api.routes.business_analytics import _summary


def test_summary_separates_estimated_and_missing_costs():
    row = SimpleNamespace(
        id=7,
        created_at=None,
        status="open",
        snapshot={
            "channel": "Etsy",
            "items": [{"sku": "WRENCH", "quantity": 2, "price": 1500, "cost": 400}],
            "shipping": 500,
            "freight": 300,
            "fees": 200,
            "packaging": 100,
        },
    )
    result = _summary(row)
    assert result["revenue_cents"] == 3500
    assert result["costs_cents"] == 1400
    assert result["profit_cents"] == 2100
    assert result["freight_basis"] == "estimated"
    assert result["missing_inputs"] == []


def test_summary_uses_actual_freight_and_reports_missing_values():
    row = SimpleNamespace(
        id=8,
        created_at=None,
        status="completed",
        snapshot={
            "channel": "Direct",
            "items": [{"sku": "A", "quantity": 1, "price": 1000}],
            "shipping": 0,
            "shipment": {"actual": 450},
            "fees": 0,
            "packaging": 0,
        },
    )
    result = _summary(row)
    assert result["freight_cents"] == 450
    assert result["freight_basis"] == "actual"
    assert "line_0_cost" in result["missing_inputs"]
