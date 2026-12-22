"""Turns what you say into text, on this computer.

The recording is only kept in memory while it is being read. It is never saved or logged.
"""

import asyncio
import io
import logging
import time
import wave
from array import array
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from pathlib import Path

from backend.errors import InvalidRecording, SpeechFailed, SpeechNotInstalled

logger = logging.getLogger(__name__)

MAX_SECONDS = 120
# The more the model hears at once, the more memory it needs: 1.2 GB for 30 seconds, but
# 2.7 GB for 100. So a long recording is read in pieces.
PIECE_SECONDS = 20
# From telephone to studio quality.
_SAMPLE_RATES = range(8_000, 48_001)
MAX_RECORDING_BYTES = MAX_SECONDS * _SAMPLE_RATES[-1] * 2 + 1_000

# Takes the sample rate and the samples (-1 to 1), and returns the text.
Listen = Callable[[int, list[float]], str]


def load_model(folder: Path, threads: int) -> Listen:
    """Load the speech model from a folder made by scripts/get_speech_model.py."""
    import sherpa_onnx  # Here, because it is only needed once you use the microphone.

    recognizer = sherpa_onnx.OfflineRecognizer.from_transducer(
        encoder=str(folder / "encoder.int8.onnx"),
        decoder=str(folder / "decoder.int8.onnx"),
        joiner=str(folder / "joiner.int8.onnx"),
        tokens=str(folder / "tokens.txt"),
        num_threads=threads,
        model_type="nemo_transducer",
    )

    def listen(sample_rate: int, samples: list[float]) -> str:
        stream = recognizer.create_stream()
        stream.accept_waveform(sample_rate, samples)
        recognizer.decode_stream(stream)
        return stream.result.text

    return listen


class SpeechRecognizer:
    """Loads the model when you first press the microphone, and lets go of it after a while."""

    def __init__(
        self,
        folder: Path,
        threads: int,
        keep_loaded_seconds: float,
        load: Callable[[Path, int], Listen] = load_model,
    ) -> None:
        self._folder = folder
        self._threads = threads
        self._keep_loaded_seconds = keep_loaded_seconds
        self._load = load
        self._listen: Listen | None = None
        self._unload_timer: asyncio.TimerHandle | None = None
        # One worker: the model does one thing at a time, and the server stays responsive.
        self._worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="speech")

    @property
    def installed(self) -> bool:
        return (self._folder / "tokens.txt").is_file()

    async def prepare(self) -> None:
        """Load the model while you are still speaking, so that the text appears sooner."""
        await self._run(self._get_model)

    async def transcribe(self, recording: bytes) -> str:
        return await self._run(partial(self._transcribe, recording))

    def close(self) -> None:
        self._keep_for_now()
        self._worker.shutdown(wait=False, cancel_futures=True)

    async def _run[T](self, work: Callable[[], T]) -> T:
        if not self.installed:
            raise SpeechNotInstalled(
                "The speech model is not installed.",
                "Install it once with: .venv\\Scripts\\python scripts\\get_speech_model.py",
            )
        self._keep_for_now()
        loop = asyncio.get_running_loop()
        try:
            return await loop.run_in_executor(self._worker, work)
        finally:
            self._keep_for_now()
            self._unload_timer = loop.call_later(self._keep_loaded_seconds, self._unload)

    def _keep_for_now(self) -> None:
        if self._unload_timer:
            self._unload_timer.cancel()
            self._unload_timer = None

    def _unload(self) -> None:
        self._listen = None
        logger.info("Released the speech model from memory")

    # --- In the worker thread ------------------------------------------------------------

    def _get_model(self) -> Listen:
        if self._listen is None:
            started = time.perf_counter()
            try:
                self._listen = self._load(self._folder, self._threads)
            except Exception as error:
                logger.exception("Could not load the speech model")
                raise SpeechFailed(
                    "The speech model could not be loaded.",
                    "Install it again with: .venv\\Scripts\\python scripts\\get_speech_model.py",
                ) from error
            logger.info("Loaded the speech model in %.1fs", time.perf_counter() - started)
        return self._listen

    def _transcribe(self, recording: bytes) -> str:
        rate, samples = read_wav(recording)
        listen = self._get_model()
        started = time.perf_counter()
        try:
            text = " ".join(listen(rate, piece) for piece in cut_at_pauses(rate, samples))
        except Exception as error:
            logger.exception("The speech model failed")
            raise SpeechFailed("The recording could not be understood.", "Try again.") from error
        # What was said is private: never log it.
        logger.info(
            "Understood %.1fs of speech in %.1fs", len(samples) / rate, time.perf_counter() - started
        )
        return " ".join(text.split())


def cut_at_pauses(rate: int, samples: list[float]) -> Iterator[list[float]]:
    """Cut a long recording at its quietest moments, so that no word is split."""
    longest = PIECE_SECONDS * rate
    moment = rate // 4

    def loudness(at: int) -> float:
        return sum(sample * sample for sample in samples[at : at + moment])

    start = 0
    while len(samples) - start > longest:
        # Look in the second half, so that the pieces do not become too short.
        moments = range(start + longest // 2, start + longest - moment, moment // 2)
        end = min(moments, key=loudness) + moment // 2
        yield samples[start:end]
        start = end
    yield samples[start:]


def read_wav(recording: bytes) -> tuple[int, list[float]]:
    """The sample rate and the samples of a 16-bit WAV recording with one channel."""
    try:
        with wave.open(io.BytesIO(recording)) as wav:
            if wav.getnchannels() != 1 or wav.getsampwidth() != 2:
                raise InvalidRecording("The recording must be a 16-bit WAV file with one channel.")
            rate = wav.getframerate()
            data = wav.readframes(wav.getnframes())
    except (wave.Error, EOFError) as error:
        raise InvalidRecording("This is not a WAV recording.") from error
    if rate not in _SAMPLE_RATES:
        raise InvalidRecording("The recording must have between 8,000 and 48,000 samples a second.")
    samples = array("h", data[: len(data) // 2 * 2])
    if len(samples) > MAX_SECONDS * rate:
        raise InvalidRecording(f"A recording can be at most {MAX_SECONDS} seconds long.")
    return rate, [sample / 32768 for sample in samples]
