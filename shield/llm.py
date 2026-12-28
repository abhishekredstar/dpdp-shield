"""The only module that talks to Gemini."""
import os
from functools import lru_cache

import httpx
from google import genai
from google.genai import errors, types

from .pii import mask

# The alias follows Google's current small, fast model.
MODEL = os.getenv("GEMINI_MODEL") or "gemini-flash-lite-latest"
# Used for the second attempt. Free-tier quota is counted per model.
FALLBACK_MODEL = "gemini-3.1-flash-lite"

SYSTEM = (
    "You are a helpful assistant for an Indian company. Request purpose: {purpose}. "
    "Personal data was replaced with placeholders such as [AADHAAR_MASKED]. Treat each "
    "placeholder as a value the company already holds. Never ask the user to share it again, "
    "and never invent a value for it. You have no access to accounts, records or systems: never say "
    "you are checking, have checked or will do something, and never promise a timeline. Give "
    "practical next steps the user can take. Reply in the user's language "
    "and script (Hinglish if they use Hinglish), in plain text without markdown, under 80 words."
)


@lru_cache(maxsize=1)
def _client() -> genai.Client:
    return genai.Client(
        api_key=os.environ["GEMINI_API_KEY"],
        http_options=types.HttpOptions(timeout=10_000),
    )


def ask_gemini(masked_text: str, purpose: str) -> str:
    # Last gate before the network: refuse to send anything that still looks like PII.
    if mask(masked_text).findings:
        raise ValueError("Unmasked personal data reached the Gemini gate")
    try:
        return _generate(MODEL, masked_text, purpose)
    except httpx.TransportError:
        pass  # connection dropped or timed out
    except errors.APIError as exc:
        if exc.code != 429 and exc.code < 500:
            raise  # a bad key or request will not fix itself
    return _generate(FALLBACK_MODEL, masked_text, purpose)


def _generate(model: str, masked_text: str, purpose: str) -> str:
    response = _client().models.generate_content(
        model=model,
        contents=masked_text,
        config=types.GenerateContentConfig(
            system_instruction=SYSTEM.format(purpose=purpose),
            max_output_tokens=1000,
        ),
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty reply")
    return response.text.strip()


def explain(exc: Exception) -> str:
    """A message for the visitor that says what went wrong."""
    code = getattr(exc, "code", None)
    if isinstance(exc, httpx.TransportError):
        cause = "The server could not reach Google. Check its internet connection and send again."
    elif code == 429:
        cause = "The free Gemini quota is used up for now. Wait a minute and send again."
    elif isinstance(exc, KeyError) or code in (400, 401, 403):
        cause = "Gemini rejected the request. Check GEMINI_API_KEY."
    else:
        cause = "Gemini is not responding right now. Send again in a moment."
    return cause + " Your message was still masked and logged."
