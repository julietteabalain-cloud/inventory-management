"""
Tests that the mock data files agree with each other.
"""


class TestDataIntegrity:
    """Test suite for cross-file consistency of the mock data."""

    def test_order_numbers_and_ids_unique(self, client):
        """Test that no two orders share an id or order number."""
        orders = client.get("/api/orders").json()
        assert len({o["id"] for o in orders}) == len(orders)
        assert len({o["order_number"] for o in orders}) == len(orders)

    def test_order_category_matches_first_item(self, client):
        """Test that each order's category is the category of its first item."""
        category_by_sku = {i["sku"]: i["category"] for i in client.get("/api/inventory").json()}
        for order in client.get("/api/orders").json():
            assert order["category"] == category_by_sku[order["items"][0]["sku"]]

    def test_mechanical_parts_not_labelled_sensors(self, client):
        """Test that springs and pulleys sit in their own category, not Sensors."""
        by_sku = {i["sku"]: i["category"] for i in client.get("/api/inventory").json()}
        for sku in ("PLY-901", "SPR-601", "SPR-602"):
            assert by_sku[sku] == "Mechanical Parts"

    def test_mechanical_parts_category_filter(self, client):
        """Test that the new category can be filtered on."""
        items = client.get("/api/inventory?category=mechanical parts").json()
        assert {i["sku"] for i in items} == {"PLY-901", "SPR-601", "SPR-602"}

    def test_backlog_references_real_inventory_and_orders(self, client):
        """Test that every backlog row points at a real SKU, order and shortage."""
        inventory = {i["sku"]: i for i in client.get("/api/inventory").json()}
        order_numbers = {o["order_number"] for o in client.get("/api/orders").json()}

        for item in client.get("/api/backlog").json():
            assert item["item_sku"] in inventory
            assert item["item_name"] == inventory[item["item_sku"]]["name"]
            assert item["order_id"] in order_numbers
            assert item["quantity_available"] == inventory[item["item_sku"]]["quantity_on_hand"]
            assert item["quantity_needed"] > item["quantity_available"]
