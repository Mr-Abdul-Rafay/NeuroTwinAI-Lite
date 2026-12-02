import pytest
from fastapi.testclient import TestClient
from app.main import app
from app import auth, database

client = TestClient(app, raise_server_exceptions=False)

def test_cors_headers_on_401():
    response = client.get("/api/patients", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 401
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert response.headers.get("access-control-allow-credentials") == "true"

def test_cors_headers_on_preflight_options():
    response = client.options(
        "/api/patients",
        headers={
            "Origin": "http://127.0.0.1:5173",
            "Access-Control-Request-Method": "GET",
        }
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"

def test_cors_headers_on_unhandled_500():
    # Route that triggers an unhandled exception to test 500 CORS preservation
    @app.get("/api/test-trigger-500")
    def trigger_error():
        raise RuntimeError("Test unhandled server exception for CORS testing")

    response = client.get("/api/test-trigger-500", headers={"Origin": "http://localhost:5173"})
    assert response.status_code == 500
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"
    assert response.headers.get("access-control-allow-credentials") == "true"
    assert "Internal server error" in response.text

def test_get_all_patients_with_valid_token():
    token = auth.create_access_token({"email": "test@test.com", "full_name": "Test Clinician"})
    response = client.get(
        "/api/patients",
        headers={
            "Authorization": f"Bearer {token}",
            "Origin": "http://127.0.0.1:5173"
        }
    )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://127.0.0.1:5173"
    data = response.json()
    assert data["status"] == "success"
    assert isinstance(data["patients"], list)
