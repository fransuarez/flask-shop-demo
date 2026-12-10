import pytest
import sys
from pathlib import Path
import jwt

sys.path.insert(0, str(Path(__file__).parent.parent))
import app as shop
from auth import JWT_SECRET, JWT_ALGORITHM, create_token


@pytest.fixture
def client(monkeypatch):
    monkeypatch.setattr(shop, "fetch_products", lambda: [])
    shop.app.config.update(TESTING=True, SECRET_KEY="test-secret")
    with shop.app.test_client() as client:
        yield client


def test_login_admin_returns_token(client):
    response = client.post("/login", json={"username": "admin", "password": "admin123"})
    assert response.status_code == 200
    data = response.get_json()
    assert "token" in data
    assert data["role"] == "admin"

    # Verify token is valid
    payload = jwt.decode(data["token"], JWT_SECRET, algorithms=[JWT_ALGORITHM])
    assert payload["sub"] == "admin"
    assert payload["role"] == "admin"


def test_login_user_returns_token(client):
    response = client.post("/login", json={"username": "user", "password": "user123"})
    assert response.status_code == 200
    data = response.get_json()
    assert data["role"] == "user"


def test_login_invalid_credentials(client):
    response = client.post("/login", json={"username": "admin", "password": "wrong"})
    assert response.status_code == 401


def test_admin_endpoint_with_admin_token(client):
    # Get admin token
    login_resp = client.post("/login", json={"username": "admin", "password": "admin123"})
    token = login_resp.get_json()["token"]

    response = client.get("/admin/dashboard", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.get_json()["role"] == "admin"


def test_admin_endpoint_with_user_token_returns_403(client):
    # Get user token
    login_resp = client.post("/login", json={"username": "user", "password": "user123"})
    token = login_resp.get_json()["token"]

    response = client.get("/admin/dashboard", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 403
    assert response.get_json()["error"] == "Forbidden"


def test_admin_endpoint_without_token_returns_401(client):
    response = client.get("/admin/dashboard")
    assert response.status_code == 401