"""Upload checks reject a bad file before it is queued."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from copilot.api.app import register_routes
from copilot.uploads.validate import validate_upload


def test_empty_file_is_rejected() -> None:
    response = _client().post(
        "/api/uploads",
        files={"file": ("notes.txt", b"", "text/plain")},
    )

    assert response.status_code == 400
    assert response.json()["error"]["code"] == "empty_file"


def test_pdf_name_without_pdf_bytes_is_rejected() -> None:
    response = _client().post(
        "/api/uploads",
        files={"file": ("guide.pdf", b"not a pdf", "application/pdf")},
    )

    assert response.status_code == 415
    assert response.json()["error"]["code"] == "unsupported_type"


def test_oversize_file_is_rejected() -> None:
    app = FastAPI()
    register_routes(app)
    app.state.max_upload_bytes = 4
    response = TestClient(app).post(
        "/api/uploads",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )

    assert response.status_code == 413
    assert response.json()["error"]["code"] == "too_large"


def test_small_text_file_is_accepted() -> None:
    accepted = validate_upload("notes.txt", b"hello", max_bytes=100)

    assert accepted.filename == "notes.txt"
    assert accepted.kind == "text"
    assert accepted.mime == "text/plain"
    assert accepted.content == b"hello"


def _client() -> TestClient:
    app = FastAPI()
    register_routes(app)
    return TestClient(app)
