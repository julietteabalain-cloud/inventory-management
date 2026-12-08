"""
Tests for task API endpoints.
"""
import pytest


def _create(client, **overrides):
    payload = {"title": "Check stock", "priority": "high", "dueDate": "2025-10-08"}
    payload.update(overrides)
    return client.post("/api/tasks", json=payload)


class TestTasksEndpoints:
    """Test suite for task endpoints."""

    def test_get_tasks_empty(self, client):
        """Test that there are no API tasks before any is created."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Test creating a task returns it as pending with a server-assigned id."""
        response = _create(client)
        assert response.status_code == 201

        task = response.json()
        assert task["title"] == "Check stock"
        assert task["priority"] == "high"
        assert task["dueDate"] == "2025-10-08"
        assert task["status"] == "pending"
        # Ids start above the client's built-in mock task ids (1-4)
        assert task["id"] > 4

    def test_create_task_trims_title(self, client):
        """Test that surrounding whitespace is removed from the title."""
        assert _create(client, title="  Review  ").json()["title"] == "Review"

    def test_create_task_blank_title(self, client):
        """Test that a blank title is rejected."""
        response = _create(client, title="   ")
        assert response.status_code == 400
        assert "detail" in response.json()

    def test_create_task_invalid_priority(self, client):
        """Test that an unknown priority fails validation."""
        assert _create(client, priority="urgent").status_code == 422

    def test_get_tasks_newest_first(self, client):
        """Test that tasks are listed newest first."""
        first = _create(client, title="first").json()
        second = _create(client, title="second").json()

        ids = [t["id"] for t in client.get("/api/tasks").json()]
        assert ids == [second["id"], first["id"]]

    def test_toggle_task(self, client):
        """Test toggling a task back and forth between pending and completed."""
        task_id = _create(client).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.json()["status"] == "pending"

    def test_delete_task(self, client):
        """Test deleting a task removes it from the list."""
        task_id = _create(client).json()["id"]

        assert client.delete(f"/api/tasks/{task_id}").status_code == 204
        assert client.get("/api/tasks").json() == []

    @pytest.mark.parametrize("method", ["patch", "delete"])
    def test_nonexistent_task(self, client, method):
        """Test that toggling or deleting an unknown task returns 404."""
        response = getattr(client, method)("/api/tasks/99999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()
