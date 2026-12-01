"""Health check answers with one sentence and does not need a database."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from copilot.api.app import register_routes
from copilot.config import cors_origin_list


def test_health_says_it_is_running() -> None:
    app = FastAPI()
    register_routes(app)

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain")
    assert response.text == "I am running."


def test_cors_origins_split_and_trim() -> None:
    assert cors_origin_list(" http://localhost:5173, http://localhost:8080/ ") == [
        "http://localhost:5173",
        "http://localhost:8080",
    ]
