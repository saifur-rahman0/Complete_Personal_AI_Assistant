"""Tests for gateway entertainment proxy path validation and forwarding."""

from fastapi import FastAPI
from fastapi.testclient import TestClient

from gateway.api.routes import entertainment as gw_ent


def test_validate_subpath_blocks_traversal_and_bad_chars():
    assert gw_ent._validate_subpath("") == "entertainment"
    assert gw_ent._validate_subpath("media/med_123/rating") == "entertainment/media/med_123/rating"
    for bad in ("../secrets", "media/../../etc", "media/bad space", "media/a;b"):
        try:
            gw_ent._validate_subpath(bad)
            assert False, f"Expected HTTPException for {bad}"
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 404


def test_entertainment_proxy_forwards_headers_and_body(monkeypatch):
    captured = {}

    class _FakeResp:
        status_code = 200

        def json(self):
            return {"ok": True}

    async def fake_proxy(base_url, method, path, params=None, json_body=None, headers=None, timeout=10.0, retries=0):
        captured["method"] = method
        captured["path"] = path
        captured["params"] = params
        captured["json_body"] = json_body
        captured["headers"] = headers
        return _FakeResp()

    monkeypatch.setattr(gw_ent, "proxy_request", fake_proxy)
    app = FastAPI()
    app.include_router(gw_ent.router)
    client = TestClient(app)

    r = client.post(
        "/api/v1/entertainment/media?dry=1",
        json={"title": "Dune"},
        headers={"X-User-Id": "user_42"},
    )
    assert r.status_code == 200
    assert captured["method"] == "POST"
    assert captured["path"] == "/api/v1/entertainment/media"
    assert captured["headers"] == {"X-User-Id": "user_42"}
    assert captured["json_body"] == {"title": "Dune"}


def test_entertainment_cover_proxy_serves_binary_bytes(monkeypatch):
    from fastapi.testclient import TestClient

    png_bytes = b"\x89PNG\r\n\x1a\nfake"

    class _FakeImgResp:
        status_code = 200
        content = png_bytes
        headers = {"content-type": "image/png", "cache-control": "public, max-age=86400"}

    async def fake_proxy(base_url, method, path, params=None, json_body=None, headers=None, timeout=10.0, retries=0):
        assert method == "GET"
        assert path == "/api/v1/entertainment/covers/poster_0123456789abcdef.png"
        return _FakeImgResp()

    monkeypatch.setattr(gw_ent, "proxy_request", fake_proxy)
    app = FastAPI()
    app.include_router(gw_ent.router)
    client = TestClient(app)

    res = client.get("/api/v1/entertainment/covers/poster_0123456789abcdef.png")
    assert res.status_code == 200
    assert res.headers["content-type"] == "image/png"
    assert res.content == png_bytes

    bad = client.get("/api/v1/entertainment/covers/bad..name.exe")
    assert bad.status_code == 404

