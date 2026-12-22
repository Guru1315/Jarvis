import httpx2


def test_app_is_healthy_even_when_ollama_is_down(client, ollama):
    ollama.connect_error = httpx2.ConnectError("refused")
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "ok"


def test_ollama_ready(client, ollama):
    ollama.loaded = ["qwen3:4b"]
    response = client.get("/health/ollama")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["ollama_version"] == "0.40.25"
    assert body["model_installed"] is True
    assert body["model_loaded"] is True


def test_ollama_down(client, ollama):
    ollama.connect_error = httpx2.ConnectError("refused")
    response = client.get("/health/ollama")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"
    assert "ollama serve" in response.json()["hint"]


def test_ollama_hangs(client, ollama):
    ollama.connect_error = httpx2.ReadTimeout("slow")
    response = client.get("/health/ollama")
    assert response.status_code == 503
    assert response.json()["status"] == "unavailable"


def test_model_not_installed(client, ollama):
    ollama.installed = ["llama3:latest"]
    response = client.get("/health/ollama")
    assert response.status_code == 503
    assert response.json()["status"] == "model_not_installed"
    assert response.json()["hint"] == "Install it with: ollama pull qwen3:4b"


def test_model_name_without_a_tag_means_latest(client, ollama, settings):
    settings.model = "llama3"
    ollama.installed = ["llama3:latest"]
    assert client.get("/health/ollama").json()["status"] == "ok"
