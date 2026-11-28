from pathlib import Path
from fastapi.testclient import TestClient

from server.server import app


def test_v2_routes_serve_built_spa_and_preserve_v1():
    client = TestClient(app)

    v1_res = client.get("/admin")
    assert v1_res.status_code == 200
    assert "번역 관리 대시보드" in v1_res.text

    v2_index = Path("server/static/v2/index.html")
    assert v2_index.exists(), "frontend/npm run build output must exist at server/static/v2/index.html"

    for path in ("/v2", "/v2/translations", "/v2/analytics", "/v2/unclassified", "/v2/restore", "/v2/highlights"):
        res = client.get(path)
        assert res.status_code == 200
        assert "no-cache" in res.headers.get("cache-control", "")
        assert "LANOVEL Admin V2" in res.text
