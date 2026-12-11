from fastapi import FastAPI
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.access import COOKIE_NAME, install_access_control
from app.config import LLMSettings, Settings

TEST_CODE = "local-test-only-access-code-0123456"


def make_client(tmp_path, code=TEST_CODE, *, required=True):
    app = FastAPI()
    settings = Settings(
        llm=LLMSettings(api_key="test", base_url="http://example.test", text_model="test", vision_model="test"),
        data_dir=tmp_path,
        database_url="sqlite+aiosqlite:///:memory:",
        access_code=SecretStr(code),
        require_login=required,
        secure_session_cookie=True,
    )
    install_access_control(app, settings)

    @app.get("/api/v1/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/v1/files/example.pdf")
    def document():
        return {"source": "private"}

    return TestClient(app, base_url="https://example.test")


def test_session_is_required_for_direct_file_links_and_revoked_on_logout(tmp_path):
    client = make_client(tmp_path)
    session = "/api/v1/access/session"
    login = "/api/v1/access/login"
    file = "/api/v1/files/example.pdf"
    assert client.get("/api/v1/health").status_code == 200
    assert client.get(session).json() == {"required": True, "configured": True, "authenticated": False}
    assert client.get(file).status_code == 401
    assert client.get("/openapi.json").status_code == 401
    assert client.post(login, json={"code": "invalid"}).status_code == 401
    assert client.post(login, json={"code": TEST_CODE}, headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403

    response = client.post(login, json={"code": TEST_CODE})
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    cookie_header = response.headers["set-cookie"].lower()
    assert all(flag in cookie_header for flag in ("httponly", "secure", "samesite=strict"))
    token = client.cookies.get(COOKIE_NAME)
    assert token
    assert client.get(file).json() == {"source": "private"}

    assert client.post("/api/v1/access/logout").status_code == 204
    assert client.get(file, headers={"Cookie": f"{COOKIE_NAME}={token}"}).status_code == 401


def test_required_mode_without_a_code_keeps_files_locked(tmp_path):
    client = make_client(tmp_path, "")
    assert client.get("/api/v1/access/session").json() == {
        "required": True, "configured": False, "authenticated": False,
    }
    assert client.get("/api/v1/files/example.pdf").status_code == 401
    assert client.post("/api/v1/access/login", json={"code": TEST_CODE}).status_code == 503
