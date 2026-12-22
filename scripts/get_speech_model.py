"""Download the speech model once, so that JARVIS can understand what you say.

    .venv\\Scripts\\python scripts\\get_speech_model.py

The model is Parakeet TDT 0.6B v2 by NVIDIA (licence: CC BY 4.0), prepared by the sherpa-onnx
project. After the download, JARVIS needs no internet for it.
"""

import hashlib
import shutil
import sys
import tarfile
import tempfile
import time
import urllib.request
from http.client import HTTPException
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backend.config.settings import Settings  # noqa: E402

NAME = "sherpa-onnx-nemo-parakeet-tdt-0.6b-v2-int8"
URL = f"https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2"
# If the file on the server ever changes, it is refused instead of being used.
SHA256 = "6fc4426b54aa549a0019b8a75b8dea59164e71790a37ac56a045ad57f915f714"

MAX_FAILURES = 5  # in a row, without receiving anything


class DownloadFailed(Exception):
    pass


def install(url: str, sha256: str, folder: Path) -> None:
    """Download and unpack a model. The folder only appears once everything is complete."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder.parent, prefix="download-") as temporary:
        archive = Path(temporary) / "model.tar.bz2"
        if _download(url, archive) != sha256:
            raise DownloadFailed("The file is damaged or was changed. Nothing was installed.")
        print("Unpacking. This can take a few minutes.", flush=True)
        unpacked = Path(temporary) / "model"
        with tarfile.open(archive) as tar:
            # "data" refuses anything that would be written outside this folder.
            tar.extractall(unpacked, filter="data")
        [content] = unpacked.iterdir()
        shutil.rmtree(content / "test_wavs", ignore_errors=True)
        if folder.exists():
            shutil.rmtree(folder)
        content.rename(folder)


def _download(url: str, target: Path) -> str:
    """Returns the checksum. After a lost connection it continues where it was."""
    checksum = hashlib.sha256()
    done = shown = failures = 0
    with target.open("wb") as file:
        while True:
            before = done
            try:
                rest = urllib.request.Request(url, headers={"Range": f"bytes={done}-"})
                with urllib.request.urlopen(rest, timeout=60) as response:
                    total = done + int(response.headers["Content-Length"])
                    while block := response.read(1 << 18):
                        file.write(block)
                        checksum.update(block)
                        done += len(block)
                        if done * 20 // total > shown:
                            shown = done * 20 // total
                            print(f"{shown * 5:3}%  {done / 1e6:.0f} of {total / 1e6:.0f} MB", flush=True)
                if done == total:
                    return checksum.hexdigest()
                problem = "The connection was lost."
            except (OSError, HTTPException) as error:
                problem = str(error)
            failures = 1 if done > before else failures + 1
            if failures == MAX_FAILURES:
                raise DownloadFailed(f"The download failed. {problem}")
            time.sleep(failures)


def main() -> None:
    folder = Settings().speech_model
    if (folder / "tokens.txt").is_file():
        print(f"The speech model is already installed in {folder}")
        return
    print(f"Downloading {NAME}", flush=True)
    try:
        install(URL, SHA256, folder)
    except DownloadFailed as error:
        sys.exit(str(error))
    print("Done. Press the microphone button in JARVIS and speak.")


if __name__ == "__main__":
    main()
