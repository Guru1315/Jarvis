import re

import pytest

from backend.config.settings import PROJECT_ROOT

FRONTEND = PROJECT_ROOT / "frontend"


def test_page_is_served(client):
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert "<title>JARVIS</title>" in response.text


@pytest.mark.parametrize(
    ("path", "kind"), [("/js/app.js", "text/javascript"), ("/css/style.css", "text/css")]
)
def test_files_have_the_type_browsers_insist_on(client, path, kind):
    response = client.get(path)
    assert response.status_code == 200
    assert response.headers["content-type"].startswith(kind)


def test_page_may_only_talk_to_jarvis(client):
    policy = client.get("/").headers["content-security-policy"]
    assert "default-src 'self'" in policy
    assert "unsafe" not in policy


def test_documentation_page_may_talk_to_nobody_but_jarvis(client):
    # It loads its scripts from a public server, which the strict policy would block.
    response = client.get("/docs")
    assert response.status_code == 200
    policy = response.headers["content-security-policy"]
    assert "script-src https://cdn.jsdelivr.net" in policy and "connect-src 'self'" in policy


def test_page_can_be_installed_like_an_app(client):
    response = client.get("/manifest.webmanifest")
    assert response.headers["content-type"].startswith("application/manifest+json")
    manifest = response.json()
    assert manifest["display"] == "standalone" and manifest["start_url"] == "/"
    assert {"192x192", "512x512"} <= {icon["sizes"] for icon in manifest["icons"]}
    for icon in manifest["icons"]:
        width = int(icon["sizes"].split("x")[0])
        image = client.get(f"/{icon['src']}").content
        assert image[:4] == b"\x89PNG" and int.from_bytes(image[16:20]) == width


def test_files_outside_the_page_folder_are_not_served(client):
    for path in ("/../README.md", "/%2e%2e/README.md", "/..%5cREADME.md", "/.env"):
        assert client.get(path).status_code == 404


def test_api_errors_are_not_replaced_by_the_page(client):
    response = client.get("/api/nothing-here", headers={"accept": "text/html"})
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "http_404"


def test_page_loads_nothing_from_the_internet():
    for file in FRONTEND.rglob("*.*"):
        if file.parent.name == "icons":
            continue
        text = file.read_text(encoding="utf-8")
        assert not re.search(r"""(?:src|href)=["'](?:https?:)?//|url\((?!#)|@import""", text), file.name


def test_every_element_the_scripts_look_up_exists():
    html = (FRONTEND / "index.html").read_text(encoding="utf-8")
    scripts = "".join(file.read_text(encoding="utf-8") for file in FRONTEND.glob("js/*.js"))
    wanted = set(re.findall(r"\$\(\"([\w-]+)\"\)", scripts))
    assert len(wanted) > 20
    assert wanted <= set(re.findall(r'id="([\w-]+)"', html))
