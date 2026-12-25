import sys

import pytest

from backend.config.settings import PROJECT_ROOT, Settings

sys.path.insert(0, str(PROJECT_ROOT / "scripts"))
import make_secret  # noqa: E402

REST = "# Private\nJARVIS_PORT=8001\n{}\n# JARVIS_EMAIL_WEBHOOK=https://flows.example.com/x\n"


@pytest.mark.parametrize(
    "line",
    ["# JARVIS_WEBHOOK_SECRET=", "JARVIS_WEBHOOK_SECRET=", "#JARVIS_WEBHOOK_SECRET=too short"],
)
def test_the_secret_takes_the_place_of_the_empty_line(tmp_path, line):
    file = tmp_path / ".env"
    file.write_text(REST.format(line), encoding="utf-8")
    secret, made = make_secret.save(file)
    assert made and len(secret) == 64
    assert file.read_text(encoding="utf-8") == REST.format(f"JARVIS_WEBHOOK_SECRET={secret}")
    assert Settings(_env_file=file).webhook_secret.get_secret_value() == secret


def test_it_also_works_without_a_line_or_a_file(tmp_path):
    for file, before in ((tmp_path / "a", None), (tmp_path / "b", "JARVIS_PORT=8001")):
        if before:
            file.write_text(before, encoding="utf-8")
        secret, _ = make_secret.save(file)
        assert Settings(_env_file=file).webhook_secret.get_secret_value() == secret
        assert file.read_text(encoding="utf-8").startswith(before or "JARVIS_WEBHOOK_SECRET=")


def test_a_secret_in_use_is_only_replaced_on_purpose(tmp_path):
    file = tmp_path / ".env"
    first, _ = make_secret.save(file)
    assert make_secret.save(file) == (first, False)
    second, made = make_secret.save(file, new=True)
    assert made and second != first and first not in file.read_text(encoding="utf-8")


def test_the_secret_is_never_shown(tmp_path, monkeypatch, capsys):
    copied = []
    monkeypatch.setattr(make_secret, "PROJECT_ROOT", tmp_path)
    monkeypatch.setattr(make_secret, "copy", lambda secret: copied.append(secret) or True)
    monkeypatch.setattr(sys, "argv", ["make_secret.py"])
    make_secret.main()
    make_secret.main()
    assert copied[0] == copied[1] and copied[0] not in capsys.readouterr().out
