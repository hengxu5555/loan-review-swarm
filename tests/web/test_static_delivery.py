from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from loanreview.web.static import mount_workbench


def test_spa_navigation_works_but_missing_api_and_private_paths_do_not_return_html(tmp_path: Path):
    (tmp_path / "index.html").write_text("<html>workbench</html>")
    (tmp_path / "assets").mkdir()
    (tmp_path / "assets" / "app.js").write_text("console.log('app')")
    app = FastAPI()
    mount_workbench(app, tmp_path)
    client = TestClient(app)
    assert client.get("/").text == "<html>workbench</html>"
    assert client.get("/runs/abc").text == "<html>workbench</html>"
    assert client.get("/evaluations").status_code == 200
    assert client.get("/assets/app.js").headers["content-type"].startswith("text/javascript")
    for path in ("/api/v2/missing", "/.env", "/src/app.py", "/assets/missing.js", "/unknown"):
        assert client.get(path).status_code == 404


def test_static_delivery_never_follows_symlinks(tmp_path: Path):
    outside = tmp_path / "private.txt"
    outside.write_text("not public")
    public = tmp_path / "public"
    public.mkdir()
    (public / "index.html").write_text("index")
    (public / "assets").mkdir()
    (public / "assets" / "leak.js").symlink_to(outside)
    app = FastAPI()
    mount_workbench(app, public)
    assert TestClient(app).get("/assets/leak.js").status_code == 404
