from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.web import mount_web_app


def _site(tmp_path):
    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html>app shell</html>")
    (tmp_path / "assets" / "app.js").write_text("console.log(1)")
    (tmp_path / "favicon.svg").write_text("<svg/>")
    secret = tmp_path.parent / "secret.txt"
    secret.write_text("private")
    api = FastAPI()

    @api.get("/api/ping")
    def ping():
        return {"ok": True}

    assert mount_web_app(api, tmp_path)
    return TestClient(api)


def test_pages_files_and_api_each_get_the_right_answer(tmp_path):
    client = _site(tmp_path)
    assert "app shell" in client.get("/").text
    assert "app shell" in client.get("/recommendations").text  # client-side route
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/favicon.svg").text == "<svg/>"
    assert client.get("/api/ping").json() == {"ok": True}
    assert client.get("/api/missing").status_code == 404


def test_files_outside_the_site_folder_are_not_served(tmp_path):
    client = _site(tmp_path)
    response = client.get("/..%2Fsecret.txt")
    assert "private" not in response.text


def test_unbuilt_frontend_is_skipped(tmp_path):
    assert mount_web_app(FastAPI(), tmp_path) is False
