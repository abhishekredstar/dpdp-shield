"""DPDP Shield: masks personal data before a message reaches Gemini."""
import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Literal, Optional
from uuid import uuid4

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

load_dotenv()

from shield import llm  # noqa: E402  (reads environment variables on import)
from shield.limiter import RateLimiter  # noqa: E402
from shield.pii import mask  # noqa: E402
from shield.store import open_log  # noqa: E402

STATIC = Path(__file__).parent / "static"
CSP = {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; frame-ancestors 'none'"}
USER_ID = r"^[A-Za-z0-9_-]{8,64}$"

log = logging.getLogger("dpdp_shield")
app = FastAPI(title="DPDP Shield", description=__doc__)
consent_log = open_log()
limiter = RateLimiter(int(os.getenv("RATE_LIMIT_PER_MINUTE") or 10))


class MaskRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    purpose: Literal["support", "KYC-help", "payments"]
    consent: bool = Field(description="Must be true: the user agreed to this purpose")
    user_id: Optional[str] = Field(default=None, pattern=USER_ID)
    stream: bool = Field(default=False, description="Send the masked result first, then the reply, "
                                                    "as two lines of JSON")


def client_ip(request: Request) -> str:
    # Vercel overwrites this header, so visitors cannot forge it there.
    if os.getenv("VERCEL"):
        return request.headers.get("x-forwarded-for", "unknown").split(",")[0].strip()
    return request.client.host if request.client else "unknown"


@app.post("/mask")
def mask_only(body: MaskRequest):
    """Mask text for any app or model. Calls no AI model and stores nothing."""
    result = mask(body.message)
    return {"masked": result.masked, "findings": [f._asdict() for f in result.findings],
            "counts": result.counts}


@app.post("/chat")
def chat(body: ChatRequest, request: Request):
    if not body.consent:
        raise HTTPException(403, "Consent is required before the message can be processed.")
    user_id = body.user_id or f"u_{uuid4().hex}"
    if mask(user_id).findings:
        raise HTTPException(422, "Use a pseudonymous user ID, not a phone number or PAN.")
    wait = limiter.retry_after(client_ip(request))
    if wait:
        raise HTTPException(429, f"Too many messages. Try again in {wait} seconds.",
                            headers={"Retry-After": str(wait)})

    result = mask(body.message)
    # Log first: if the consent record cannot be written, nothing is sent.
    consent_log.record(user_id, body.purpose, result.counts,
                       hashlib.sha256(result.masked.encode()).hexdigest())
    masked = {
        "user_id": user_id,
        "masked": result.masked,
        "findings": [f._asdict() for f in result.findings],
        "counts": result.counts,
    }
    if not body.stream:
        return {**masked, **get_reply(result.masked, body.purpose)}

    def lines():
        yield json.dumps(masked) + "\n"
        yield json.dumps(get_reply(result.masked, body.purpose)) + "\n"

    return StreamingResponse(lines(), media_type="application/x-ndjson",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


def get_reply(masked_text: str, purpose: str) -> dict:
    try:
        return {"reply": llm.ask_gemini(masked_text, purpose), "error": None}
    except Exception as exc:
        # Log the class and status only. Error text could contain message content.
        log.warning("Gemini call failed: %s %s", type(exc).__name__, getattr(exc, "code", ""))
        return {"reply": None, "error": llm.explain(exc)}


@app.delete("/users/{user_id}")
def erase(user_id: str):
    return {"user_id": user_id, **consent_log.erase(user_id)}


@app.get("/audit/data")
def audit_data():
    return consent_log.summary()


@app.get("/health")
def health():
    return {"ok": True, "model": llm.MODEL, "storage": consent_log.db.name,
            "gemini_key_set": bool(os.getenv("GEMINI_API_KEY"))}


@app.get("/", include_in_schema=False)
def home():
    return FileResponse(STATIC / "index.html", headers=CSP)


@app.get("/audit", include_in_schema=False)
def audit():
    return FileResponse(STATIC / "audit.html", headers=CSP)


app.mount("/static", StaticFiles(directory=STATIC), name="static")
