import io

from fastapi.testclient import TestClient

from app import jobs
from app.main import app

client = TestClient(app)


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"] is True


def test_rejects_wrong_extension():
    r = client.post("/api/reviews", files={"file": ("notes.txt", io.BytesIO(b"hello"), "text/plain")})
    assert r.status_code == 415


def test_rejects_unreadable_video():
    r = client.post("/api/reviews", files={"file": ("ep.mp4", io.BytesIO(b"not really a video"), "video/mp4")})
    assert r.status_code == 422 and "could not be read" in r.json()["detail"]


def test_unknown_and_malicious_ids():
    assert client.get("/api/reviews/nope").status_code == 404
    assert client.get("/api/reviews/..%2F..%2Fetc").status_code == 404
    assert client.get("/api/reviews/x/files/../../secret").status_code == 404


def test_no_global_listing():
    assert client.get("/api/reviews").json() == []
    assert client.get("/api/reviews?ids=does-not-exist").json() == []


def test_admin_is_hidden_without_token():
    assert client.get("/api/admin/series").status_code == 404
    assert client.get("/api/admin/series", headers={"Authorization": "Bearer guess"}).status_code == 404


def test_review_ids_are_unguessable():
    jid, _ = jobs.create("x.mp4")
    assert len(jid.split("-")[-1]) == 16
