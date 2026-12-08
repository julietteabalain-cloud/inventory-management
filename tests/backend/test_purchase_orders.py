"""
Tests for purchase order API endpoints (created from backlog shortages).
"""


def _payload(backlog_item_id, **overrides):
    payload = {
        "backlog_item_id": backlog_item_id,
        "supplier_name": "Apex Components",
        "quantity": 100,
        "unit_cost": 12.5,
        "expected_delivery_date": "2025-12-01",
        "notes": "Rush",
    }
    payload.update(overrides)
    return payload


def _first_backlog_id(client):
    return client.get("/api/backlog").json()[0]["id"]


class TestPurchaseOrderEndpoints:
    """Test suite for purchase order endpoints."""

    def test_create_purchase_order(self, client):
        """Test creating a purchase order for a backlog item."""
        backlog_id = _first_backlog_id(client)
        response = client.post("/api/purchase-orders", json=_payload(backlog_id))
        assert response.status_code == 201

        po = response.json()
        assert po["id"].startswith("PO-")
        assert po["backlog_item_id"] == backlog_id
        assert po["status"] == "Pending"
        assert po["quantity"] == 100

    def test_backlog_reflects_purchase_order(self, client):
        """Test that the backlog exposes the PO so the dashboard shows 'View PO'."""
        backlog_id = _first_backlog_id(client)
        po = client.post("/api/purchase-orders", json=_payload(backlog_id)).json()

        item = next(i for i in client.get("/api/backlog").json() if i["id"] == backlog_id)
        assert item["has_purchase_order"] is True
        assert item["purchase_order_id"] == po["id"]
        assert item["purchase_order"]["id"] == po["id"]

    def test_backlog_without_purchase_order(self, client):
        """Test that backlog items without a PO have no PO id."""
        for item in client.get("/api/backlog").json():
            assert item["has_purchase_order"] is False
            assert item["purchase_order_id"] is None

    def test_get_purchase_order_by_backlog_item(self, client):
        """Test fetching the PO created for a backlog item."""
        backlog_id = _first_backlog_id(client)
        created = client.post("/api/purchase-orders", json=_payload(backlog_id)).json()

        response = client.get(f"/api/purchase-orders/{backlog_id}")
        assert response.status_code == 200
        assert response.json()["id"] == created["id"]

    def test_get_purchase_order_not_found(self, client):
        """Test that a backlog item without a PO returns 404."""
        response = client.get(f"/api/purchase-orders/{_first_backlog_id(client)}")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    def test_create_purchase_order_unknown_backlog_item(self, client):
        """Test that an unknown backlog item returns 404."""
        response = client.post("/api/purchase-orders", json=_payload("does-not-exist"))
        assert response.status_code == 404

    def test_create_purchase_order_twice(self, client):
        """Test that a backlog item can only have one purchase order."""
        backlog_id = _first_backlog_id(client)
        assert client.post("/api/purchase-orders", json=_payload(backlog_id)).status_code == 201
        assert client.post("/api/purchase-orders", json=_payload(backlog_id)).status_code == 400

    def test_create_purchase_order_invalid_values(self, client):
        """Test that non-positive quantity and negative cost are rejected."""
        backlog_id = _first_backlog_id(client)
        assert client.post("/api/purchase-orders", json=_payload(backlog_id, quantity=0)).status_code == 400
        assert client.post("/api/purchase-orders", json=_payload(backlog_id, unit_cost=-1)).status_code == 400
