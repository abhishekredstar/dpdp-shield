# DPDP Shield

A privacy filter for AI apps, built around India's DPDP rules. It masks personal data before a message reaches the model, logs consent for each call, and erases a user's records with one request.

India's Digital Personal Data Protection (DPDP) Rules reach full compliance in May 2027. An app that sends user chats to an LLM needs a layer like this one. This project shows what that layer does. The demo uses Gemini, and `POST /mask` lets any app use the same filter in front of any model.

## Run it

You need Python 3.9 or newer and a free [Gemini API key](https://aistudio.google.com/apikey).

```bash
cp .env.example .env
```

Put your key in `.env`, then:

```bash
python3 run.py
```

Open http://localhost:8000. The first run takes about a minute because it creates a virtual environment and installs packages.

## How it works

```mermaid
flowchart LR
    U[Browser] -->|raw message, purpose, consent| R[Rate limit per IP]
    subgraph Shield [DPDP Shield server]
        R --> M[Detect and mask]
        M -->|purpose, counts, hash| L[(Consent log<br>SQLite or Turso)]
        M -->|masked text| G{Gate: any PII left?}
    end
    G -->|no| AI[Gemini]
    G -->|yes| X[Refuse to send]
    AI -->|reply| U
    A[Audit page] --> L
    E[DELETE /users/id] --> L
```

- The raw message exists only in memory while a request is being handled. It is never stored or logged.
- The demo page highlights personal data as you type. It does this by sending the text to `POST /mask` on this server, which stores nothing and calls no model.
- `shield/llm.py` is the only file that calls Gemini. It scans the text again and refuses to send anything that still matches a detector.
- The consent record is written before the call to Gemini. If it cannot be written, nothing is sent.
- If Gemini drops the connection, times out or hits its quota, the call is retried once with a second small model. If that fails too, the page says why.

| Endpoint | What it does |
|---|---|
| `POST /chat` | Takes `message`, `purpose` (`support`, `KYC-help`, `payments`), `consent: true` and an optional `user_id`. Returns the masked text, findings, counts and reply. With `stream: true` it sends the masked result first and the reply after it |
| `POST /mask` | Takes `message`. Returns the masked text, findings and counts. Calls no AI model and stores nothing |
| `DELETE /users/{id}` | Deletes every record for that user. Returns the number deleted and the number remaining |
| `GET /audit` | Audit page. `GET /audit/data` returns the same data as JSON |
| `GET /health` | Model name, storage type, and whether a key is set |
| `GET /docs` | Interactive API documentation |

Each consent log row holds the timestamp, pseudonymous user ID, purpose, count per PII type, and a SHA-256 hash of the masked text. It stores the hash rather than the masked text because masked text can still contain names.

## What it detects

| Type | Pattern | Validation |
|---|---|---|
| Aadhaar | 12 digits, optional spaces or hyphens | Starts with 2-9 and passes the Verhoeff checksum. If the text calls it an Aadhaar number, it is masked even when the checksum fails, because a mistyped number is still personal data |
| PAN | `AAAAA9999A`, any case | Not part of a longer word |
| Mobile | 10 digits starting 6-9, optional +91, 91 or 0 | Not part of a longer number |
| UPI ID | `name@handle` | No dot in the handle, which separates it from an email |
| Bank account | 9-18 digits | Needs a word like "account", "a/c", "acc" or "khata" nearby. The closest keyword decides between account and mobile |
| Email | `name@domain.tld` | Checked before UPI |
| Payment card | 16 digits starting 2-6, or 15 starting 34 or 37 | Luhn checksum, or the words "credit card" or "debit card" nearby |
| Passport | 1 letter and 7 digits | Needs "passport" nearby |
| Voter ID | 3 letters and 7 digits | Needs "voter", "EPIC" or "election" nearby |
| Driving licence | `MH12 2011 0012345` | State letters, plausible year, fixed length |
| Date of birth | Common date formats | Needs a word like "DOB", "born" or "janam" nearby |
| Name | One to three words | Only right after "my name is", "mera naam", "मेरा नाम" or "Name:" |
| Password or key | Value after "password", "OTP", "CVV", "API key" | Must contain a digit. Well-known API key formats are caught anywhere |
| IP address | IPv4 | Each part is 0-255 |
| Foreign phone | + and a country code | 8-15 digits. Counted as PHONE |

Devanagari digits (९९९९), odd dashes and zero-width spaces are also handled.

## Results

Measured on 80 hand-written messages in English, Hinglish and Hindi ([tests/messages.txt](tests/messages.txt)). A hit needs the right type and the exact characters. Run `python -m tests.evaluate` to reproduce the table.

| Type | Labelled | Caught | Missed | False alarms | Recall | Precision |
|---|---|---|---|---|---|---|
| AADHAAR | 9 | 8 | 1 | 0 | 88.9% | 100.0% |
| PAN | 7 | 6 | 1 | 0 | 85.7% | 100.0% |
| PHONE | 15 | 15 | 0 | 1 | 100.0% | 93.8% |
| UPI | 7 | 7 | 0 | 1 | 100.0% | 87.5% |
| BANK_ACCOUNT | 8 | 7 | 1 | 1 | 87.5% | 87.5% |
| EMAIL | 6 | 5 | 1 | 1 | 83.3% | 83.3% |
| CARD | 4 | 4 | 0 | 0 | 100.0% | 100.0% |
| PASSPORT | 1 | 1 | 0 | 0 | 100.0% | 100.0% |
| VOTER_ID | 1 | 1 | 0 | 0 | 100.0% | 100.0% |
| DRIVING_LICENCE | 2 | 2 | 0 | 0 | 100.0% | 100.0% |
| DATE_OF_BIRTH | 4 | 3 | 1 | 0 | 75.0% | 100.0% |
| NAME | 7 | 5 | 2 | 0 | 71.4% | 100.0% |
| SECRET | 5 | 4 | 1 | 0 | 80.0% | 100.0% |
| IP_ADDRESS | 1 | 1 | 0 | 1 | 100.0% | 50.0% |
| OVERALL | 77 | 69 | 8 | 5 | 89.6% | 93.2% |

**What it missed (8):** an Aadhaar number spelled out in words, an email written as "rahul dot sharma at gmail dot com", a PAN with a space between every character, a bank account number with no keyword nearby, two names that were not introduced ("Priya here", "regards, Arjun Mehta"), a password with no digit in it, and a birth date written as "5 tareekh August 1997".

**False alarms (5):** a company's support email address, a 10-digit order ID that looks like a mobile number, a tracking number close to the word "account", "cafe@indiranagar", which looks like a UPI ID, and a firmware version that looks like an IP address.

**How to read these numbers**

- The first 50 messages cover the six Indian identifiers. Their first run scored 90.0% recall and 91.8% precision. I then fixed one common format, a mobile number written in pairs (98 76 54 32 10).
- The other 30 messages were added with the general types. They were written before the new detectors were run on them, and nothing was tuned afterwards.
- The same author wrote the detectors and the messages. Several types have fewer than five examples, so 100% there means very little. Real traffic will score differently.
- Thirteen of the 80 messages were written to break the detectors.

There are also 226 automated tests, most of them for the detectors. They cover the checksums, hostile input built to slow the patterns down, 3,000 random message mixtures, what Gemini is sent, what the database file contains, erasure, consent and rate limiting.

```bash
.venv/bin/pip install -r requirements-dev.txt
```

```bash
.venv/bin/python -m pytest
```

## Deploy to Vercel

1. Push this folder to a GitHub repository. `.env` is ignored by git, so your key stays on your computer.
2. On [vercel.com/new](https://vercel.com/new), import the repository. Vercel detects FastAPI from `main.py`, so leave the build settings alone.
3. Under **Environment Variables**, add `GEMINI_API_KEY`.
4. Click **Deploy**, then open `/health` on your new link. `gemini_key_set` should be `true`.

**Add permanent storage before you share the link.** Vercel's disk is temporary and is not shared between server instances. Without a database, the consent log can disappear, and an erasure might not reach records held by another instance. To fix this, create a free [Turso](https://turso.tech) database (hosted SQLite) and add `TURSO_DATABASE_URL` and `TURSO_AUTH_TOKEN` in Vercel, then redeploy. `/health` will show `"storage": "turso"`.

**Before a live demo,** set `RATE_LIMIT_PER_MINUTE` to about 100 and redeploy. People on the same Wi-Fi usually share one IP address, so the default of 10 would block most of a room.

For Render or Railway, the included `Procfile` has the start command.

## Limits

- It cannot catch everything personal. It misses postal addresses, health details, and descriptions such as "the man who lives behind the temple". It finds names only when they are introduced with a phrase like "my name is".
- It does not read images, PDFs or voice. It handles text only.
- Pattern matching misses unusual formats, as the results show.
- A PAN is checked by format only. No identifier is checked against a government or bank database.
- There is no login. Anyone who knows a user's full ID can erase that user's records, so the app generates long random IDs and the audit page shortens them.
- On Vercel, the rate limit is counted separately on each server instance, so it slows abuse but is not a hard quota.
- Erasure covers this app's own database. It does not reach backups kept by a hosting provider or anything held by Google.
- Google's free Gemini tier may use submitted text to improve its products. Use fake data in the demo.
- This is a student project that demonstrates some DPDP ideas. It is not legal advice and does not make an app compliant.

## Project structure

```
main.py              API routes
shield/pii.py        detectors, Verhoeff checksum, masking
shield/llm.py        the only file that talks to Gemini
shield/store.py      consent log and erasure (SQLite or Turso)
shield/limiter.py    rate limit per IP
static/              demo page and audit page
tests/               automated tests, labelled messages, evaluate.py
run.py               starts the app locally
```
