"""English -> Arabic for the Admin maintenance notice's "Others" text.

Azure AI Translator (Translator Text API v3), called from the server only.
The key is read from the environment and never reaches a page:

  TRANSLATOR_KEY       the Translator resource's key (required)
  TRANSLATOR_REGION    the resource's region, e.g. uaenorth (needed for a
                       regional or multi-service resource)
  TRANSLATOR_ENDPOINT  optional; default https://api.cognitive.microsofttranslator.com

Requests go through the HTTPS_PROXY / HTTP_PROXY proxy when one is set.
Translation happens only when an admin saves the notice or presses
"Translate / Preview Arabic" — pages show the stored Arabic text, and
app.arabic_for keeps every result so the same text is never sent twice.
"""
from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
import uuid

DEFAULT_ENDPOINT = "https://api.cognitive.microsofttranslator.com"
TIMEOUT_SECONDS = 10


class TranslationError(Exception):
    """args[0]: not_configured | network | refused | failed — each has a
    translate_error_<code> message in i18n."""

    @property
    def code(self) -> str:
        return self.args[0] if self.args else "failed"


def to_arabic(text: str) -> str:
    """`text` (English) in Arabic. Raises TranslationError."""
    key = os.environ.get("TRANSLATOR_KEY", "").strip()
    if not key:
        raise TranslationError("not_configured")
    endpoint = (os.environ.get("TRANSLATOR_ENDPOINT") or DEFAULT_ENDPOINT).strip().rstrip("/")
    headers = {
        "Ocp-Apim-Subscription-Key": key,
        "Content-Type": "application/json; charset=UTF-8",
        "X-ClientTraceId": str(uuid.uuid4()),
    }
    region = os.environ.get("TRANSLATOR_REGION", "").strip()
    if region:
        headers["Ocp-Apim-Subscription-Region"] = region
    request = urllib.request.Request(
        f"{endpoint}/translate?api-version=3.0&from=en&to=ar&textType=plain",
        data=json.dumps([{"Text": text}]).encode("utf-8"), headers=headers, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        raise TranslationError("refused" if exc.code in (401, 403) else "failed") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise TranslationError("network") from exc
    except ValueError as exc:  # not JSON
        raise TranslationError("failed") from exc
    try:
        result = str(data[0]["translations"][0]["text"]).strip()
    except (KeyError, IndexError, TypeError) as exc:
        raise TranslationError("failed") from exc
    if not result:
        raise TranslationError("failed")
    return result
