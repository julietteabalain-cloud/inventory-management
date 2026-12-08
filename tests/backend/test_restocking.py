"""
Tests for restocking API endpoints (restocking-specific demand fields and orders).
"""
from datetime import datetime, timedelta

import pytest


def _demand_by_sku(client):
    return {f["item_sku"]: f for f in client.get("/api/demand").json()}


class TestDemandRestockingFields:
    """The demand forecast carries the data needed to price a restock."""

    def test_demand_has_restocking_fields(self, client):
        """Test that every forecast has stock, cost, supplier and lead time."""
        data = client.get("/api/demand").json()
        assert len(data) > 0

        for forecast in data:
            assert isinstance(forecast["quantity_on_hand"], int)
            assert isinstance(forecast["unit_cost"], (int, float))
            assert isinstance(forecast["supplier_name"], str)
            assert isinstance(forecast["lead_time_days"], int)
            assert forecast["quantity_on_hand"] >= 0
            assert forecast["unit_cost"] > 0
            assert forecast["lead_time_days"] > 0

    def test_demand_has_items_with_and_without_gap(self, client):
        """Test that seed data gives the recommender both needy and surplus items."""
        data = client.get("/api/demand").json()
        gaps = [f["forecasted_demand"] - f["quantity_on_hand"] for f in data]

        assert any(g > 0 for g in gaps)
        assert any(g <= 0 for g in gaps)


class TestCreateRestockingOrder:
    """Test suite for POST /api/restocking-orders."""

    def test_create_order_success(self, client):
        """Test submitting a valid single-item order."""
        forecast = _demand_by_sku(client)["WDG-001"]
        payload = {"items": [{"item_sku": "WDG-001", "quantity": 10}], "budget": 1000}

        response = client.post("/api/restocking-orders", json=payload)
        assert response.status_code == 201

        order = response.json()
        assert order["id"] == "RST-0001"
        assert order["status"] == "Submitted"
        assert order["budget"] == 1000
        assert len(order["items"]) == 1
        assert order["items"][0]["item_sku"] == "WDG-001"
        assert order["items"][0]["supplier_name"] == forecast["supplier_name"]
        assert abs(order["total_value"] - 10 * forecast["unit_cost"]) < 0.01
        assert order["lead_time_days"] == forecast["lead_time_days"]

    def test_order_uses_server_prices(self, client):
        """Test that a client cannot override unit cost or lead time."""
        forecast = _demand_by_sku(client)["WDG-001"]
        payload = {
            "items": [{"item_sku": "WDG-001", "quantity": 2, "unit_cost": 0.01, "lead_time_days": 1}],
            "budget": 1000,
        }

        order = client.post("/api/restocking-orders", json=payload).json()

        assert order["items"][0]["unit_cost"] == forecast["unit_cost"]
        assert order["items"][0]["lead_time_days"] == forecast["lead_time_days"]

    def test_order_lead_time_is_longest_line(self, client):
        """Test that the order lead time is the slowest line's lead time."""
        forecasts = _demand_by_sku(client)
        fast, slow = sorted(forecasts.values(), key=lambda f: f["lead_time_days"])[::len(forecasts) - 1]
        payload = {
            "items": [
                {"item_sku": fast["item_sku"], "quantity": 1},
                {"item_sku": slow["item_sku"], "quantity": 1},
            ],
            "budget": 100000,
        }

        order = client.post("/api/restocking-orders", json=payload).json()

        assert order["lead_time_days"] == slow["lead_time_days"]
        assert fast["lead_time_days"] < order["lead_time_days"]

    def test_order_expected_delivery_matches_lead_time(self, client):
        """Test that expected delivery is order date plus lead time."""
        payload = {"items": [{"item_sku": "FLT-405", "quantity": 5}], "budget": 1000}

        order = client.post("/api/restocking-orders", json=payload).json()

        order_date = datetime.fromisoformat(order["order_date"])
        expected = datetime.fromisoformat(order["expected_delivery"])
        assert expected - order_date == timedelta(days=order["lead_time_days"])

    def test_order_total_is_sum_of_lines(self, client):
        """Test that total_value equals the sum of line totals."""
        payload = {
            "items": [
                {"item_sku": "WDG-001", "quantity": 3},
                {"item_sku": "GSK-203", "quantity": 7},
            ],
            "budget": 100000,
        }

        order = client.post("/api/restocking-orders", json=payload).json()

        assert abs(order["total_value"] - sum(l["line_total"] for l in order["items"])) < 0.01

    def test_order_ids_increment(self, client):
        """Test that successive orders get successive ids."""
        payload = {"items": [{"item_sku": "FLT-405", "quantity": 1}], "budget": 1000}

        first = client.post("/api/restocking-orders", json=payload).json()
        second = client.post("/api/restocking-orders", json=payload).json()

        assert first["id"] == "RST-0001"
        assert second["id"] == "RST-0002"

    def test_order_exactly_at_budget_is_accepted(self, client):
        """Test that a total equal to the budget is allowed."""
        forecast = _demand_by_sku(client)["FLT-405"]
        payload = {
            "items": [{"item_sku": "FLT-405", "quantity": 10}],
            "budget": round(10 * forecast["unit_cost"], 2),
        }

        assert client.post("/api/restocking-orders", json=payload).status_code == 201

    @pytest.mark.parametrize("payload", [
        {"items": [], "budget": 1000},
        {"items": [{"item_sku": "NOPE-000", "quantity": 1}], "budget": 1000},
        {"items": [{"item_sku": "WDG-001", "quantity": 0}], "budget": 1000},
        {"items": [{"item_sku": "WDG-001", "quantity": -5}], "budget": 1000},
        {"items": [{"item_sku": "WDG-001", "quantity": 1}, {"item_sku": "WDG-001", "quantity": 2}], "budget": 1000},
        {"items": [{"item_sku": "WDG-001", "quantity": 1000}], "budget": 10},
    ], ids=["empty", "unknown-sku", "zero-qty", "negative-qty", "duplicate-sku", "over-budget"])
    def test_invalid_orders_rejected(self, client, payload):
        """Test that invalid orders return 400 with a detail message and are not stored."""
        response = client.post("/api/restocking-orders", json=payload)

        assert response.status_code == 400
        assert "detail" in response.json()
        assert client.get("/api/restocking-orders").json() == []

    def test_missing_fields_return_validation_error(self, client):
        """Test that a malformed body is rejected by Pydantic."""
        response = client.post("/api/restocking-orders", json={"items": []})
        assert response.status_code == 422


class TestGetRestockingOrders:
    """Test suite for GET /api/restocking-orders."""

    def test_empty_by_default(self, client):
        """Test that no orders exist before any are submitted."""
        response = client.get("/api/restocking-orders")
        assert response.status_code == 200
        assert response.json() == []

    def test_lists_submitted_orders_newest_first(self, client):
        """Test that submitted orders are returned newest first."""
        payload = {"items": [{"item_sku": "FLT-405", "quantity": 1}], "budget": 1000}
        client.post("/api/restocking-orders", json=payload)
        client.post("/api/restocking-orders", json=payload)

        data = client.get("/api/restocking-orders").json()

        assert [o["id"] for o in data] == ["RST-0002", "RST-0001"]

    def test_listed_order_structure(self, client):
        """Test that listed orders carry everything the Orders tab shows."""
        client.post(
            "/api/restocking-orders",
            json={"items": [{"item_sku": "WDG-001", "quantity": 2}], "budget": 1000},
        )

        order = client.get("/api/restocking-orders").json()[0]

        for field in ["id", "status", "order_date", "items", "total_value", "lead_time_days", "expected_delivery"]:
            assert field in order
        for line in order["items"]:
            for field in ["item_sku", "item_name", "supplier_name", "quantity", "unit_cost",
                          "line_total", "lead_time_days", "expected_delivery"]:
                assert field in line
