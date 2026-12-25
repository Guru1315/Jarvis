"""The only module that sends anything out of this computer: to your flows in Activepieces.

Each flow starts with a webhook, which is a web address that waits for a message. JARVIS signs
every message with a secret that only you and the flow know. The secret itself is never sent.
Anyone else who finds the address cannot use it.
"""

import hashlib
import hmac
import json
import logging
from dataclasses import dataclass
from typing import Any, Literal

import httpx2

logger = logging.getLogger(__name__)

SIGNATURE_HEADER = "X-Jarvis-Signature"
CONNECT_TIMEOUT_SECONDS = 10
# Activepieces Cloud gives a flow 30 seconds to answer.
ANSWER_TIMEOUT_SECONDS = 40


@dataclass(frozen=True)
class Outcome:
    status: Literal["done", "failed", "unknown"]
    problem: str = ""


class Activepieces:
    def __init__(self, secret: str, transport: httpx2.AsyncBaseTransport | None = None) -> None:
        self._secret = secret.encode()
        self._http = httpx2.AsyncClient(
            timeout=httpx2.Timeout(ANSWER_TIMEOUT_SECONDS, connect=CONNECT_TIMEOUT_SECONDS),
            transport=transport,
            follow_redirects=False,  # Only the address in your settings gets to see the message.
        )

    async def close(self) -> None:
        await self._http.aclose()

    async def run(self, webhook: str, message: dict[str, Any]) -> Outcome:
        """Start a flow and wait until it says that it is done.

        "I do not know" is an answer of its own. If the connection breaks after the message has
        left, the email may have been sent. Reporting that as a failure would invite you to send
        it twice.
        """
        body = json.dumps(message, ensure_ascii=False).encode()
        headers = {"Content-Type": "application/json", SIGNATURE_HEADER: self.sign(body)}
        try:
            response = await self._http.post(f"{webhook}/sync", content=body, headers=headers)
        except (httpx2.ConnectError, httpx2.ConnectTimeout, httpx2.PoolTimeout):
            return Outcome(
                "failed",
                "JARVIS could not reach Activepieces, so nothing was sent. Are you online?",
            )
        except httpx2.TimeoutException:
            return Outcome("unknown", "Activepieces did not answer in time.")
        except httpx2.HTTPError as error:
            logger.warning("The connection to Activepieces broke: %s", type(error).__name__)
            return Outcome("unknown", "The connection to Activepieces broke.")
        return self._read(response)

    def sign(self, body: bytes) -> str:
        return hmac.new(self._secret, body, hashlib.sha256).hexdigest()

    @staticmethod
    def _read(response: httpx2.Response) -> Outcome:
        code = response.status_code
        if response.is_success:
            try:
                confirmed = response.json()["done"] is True
            except (ValueError, KeyError, TypeError):
                confirmed = False
            if confirmed:
                return Outcome("done")
            return Outcome(
                "unknown",
                "Activepieces took the message but did not confirm that it is done. The last step "
                'of the flow has to be "Return Response".',
            )
        if code in (404, 410):
            return Outcome(
                "failed",
                "Activepieces does not know this flow, or it is switched off. Nothing was sent.",
            )
        if code in (401, 403):
            return Outcome("failed", "Activepieces refused the message. Nothing was sent.")
        if code == 500:
            return Outcome(
                "failed",
                "The flow in Activepieces stopped with an error, so this was probably not sent. "
                "Its latest run there says why. Often the secret or the connection to the app is "
                "wrong.",
            )
        if code >= 500 or code == 408:
            return Outcome("unknown", "Activepieces did not finish in time.")
        return Outcome("failed", f"Activepieces refused the message ({code}). Nothing was sent.")
