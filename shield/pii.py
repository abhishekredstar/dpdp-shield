"""Find and mask personal data in free text: Indian identifiers first, then general ones.

Pure functions, no I/O. The order of DETECTORS matters: once a stretch of text
is claimed by one detector, later detectors cannot claim it again.
"""
import re
import unicodedata
from typing import Dict, List, NamedTuple, Optional

TYPES = ["AADHAAR", "PAN", "PHONE", "UPI", "BANK_ACCOUNT", "EMAIL", "CARD", "PASSPORT", "VOTER_ID",
         "DRIVING_LICENCE", "DATE_OF_BIRTH", "NAME", "SECRET", "IP_ADDRESS"]


class Finding(NamedTuple):
    start: int
    end: int
    type: str
    reason: str  # shown in the UI so a reviewer can see why it was masked


class MaskResult(NamedTuple):
    masked: str
    findings: List[Finding]
    counts: Dict[str, int]


# --- Verhoeff checksum (the last digit of every Aadhaar number) -------------

_D = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 2, 3, 4, 0, 6, 7, 8, 9, 5],
    [2, 3, 4, 0, 1, 7, 8, 9, 5, 6], [3, 4, 0, 1, 2, 8, 9, 5, 6, 7],
    [4, 0, 1, 2, 3, 9, 5, 6, 7, 8], [5, 9, 8, 7, 6, 0, 4, 3, 2, 1],
    [6, 5, 9, 8, 7, 1, 0, 4, 3, 2], [7, 6, 5, 9, 8, 2, 1, 0, 4, 3],
    [8, 7, 6, 5, 9, 3, 2, 1, 0, 4], [9, 8, 7, 6, 5, 4, 3, 2, 1, 0],
]
_P = [
    [0, 1, 2, 3, 4, 5, 6, 7, 8, 9], [1, 5, 7, 6, 2, 8, 3, 0, 9, 4],
    [5, 8, 0, 3, 7, 9, 6, 1, 4, 2], [8, 9, 1, 6, 0, 4, 3, 5, 2, 7],
    [9, 4, 5, 3, 1, 2, 6, 8, 7, 0], [4, 2, 8, 6, 5, 7, 3, 9, 0, 1],
    [2, 7, 9, 3, 8, 0, 6, 4, 1, 5], [7, 0, 4, 6, 9, 1, 3, 2, 5, 8],
]


def verhoeff_valid(digits: str) -> bool:
    check = 0
    for i, ch in enumerate(reversed(digits)):
        check = _D[check][_P[i % 8][int(ch)]]
    return check == 0


def luhn_valid(digits: str) -> bool:
    """Checksum used by payment cards."""
    total = 0
    for i, ch in enumerate(reversed(digits)):
        n = int(ch) * (1 + i % 2)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


# --- Normalisation ----------------------------------------------------------

def _normalise(text: str) -> str:
    """Map look-alike characters to ASCII, one for one, so offsets still match.

    Covers Devanagari and full-width digits, odd dashes, non-breaking and
    zero-width spaces.
    """
    out = []
    for ch in text:
        if ch.isascii():
            out.append(ch)
        elif unicodedata.decimal(ch, None) is not None:
            out.append(str(unicodedata.decimal(ch)))
        elif unicodedata.category(ch) == "Pd":
            out.append("-")
        elif unicodedata.category(ch) in ("Zs", "Cf"):
            out.append(" ")
        elif ch == "\uff20":  # full-width @
            out.append("@")
        else:
            out.append(ch)
    return "".join(out)


# --- Context keywords -------------------------------------------------------

_KEYWORDS = {
    "AADHAAR": re.compile(r"\b(?:aa?dh?aa?r|uidai|uid)\b|आधार", re.I),
    "BANK_ACCOUNT": re.compile(r"\b(?:accounts?|acct|acc|a/c|ac|khaa?ta|khaa?te)\b|खाता|खाते", re.I),
    "PHONE": re.compile(
        r"\b(?:phone|mobile|mob|ph|call|contact|whats\s?app|sms|helpline)\b|फोन|मोबाइल", re.I),
    "CARD": re.compile(r"\b(?:credit|debit|atm)\s+card\b", re.I),
}
_BEFORE, _AFTER = 45, 25


def _context(text: str, start: int, end: int) -> Optional[str]:
    """Type of the closest keyword. Words before the number beat words after it."""
    before = text[max(0, start - _BEFORE):start]
    best = None
    for kind, pattern in _KEYWORDS.items():
        for m in pattern.finditer(before):
            if best is None or m.end() > best[0]:
                best = (m.end(), kind)
    if best:
        return best[1]
    after = text[end:end + _AFTER]
    for kind, pattern in _KEYWORDS.items():
        m = pattern.search(after)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), kind)
    return best[1] if best else None


# --- Detectors: each validator returns a reason, or None to reject -----------

def _email(text, m):
    return "Looks like name@domain.tld"


def _upi(text, m):
    return "Looks like name@bank, with no dot in the handle"


def _pan(text, m):
    return "Matches the PAN format AAAAA9999A"


def _aadhaar(text, m):
    digits = re.sub(r"\D", "", m.group())
    context = _context(text, *m.span())
    if digits[0] in "23456789" and verhoeff_valid(digits):
        # One in ten random numbers passes the checksum, so let "account" win.
        return None if context == "BANK_ACCOUNT" else "12 digits and the Verhoeff checksum passes"
    if context == "AADHAAR":
        return "Checksum fails, but the text calls it an Aadhaar number"
    return None


def _phone(text, m):
    has_prefix = m.group().startswith("+")
    if has_prefix and not re.match(r"\+ ?91", m.group()):
        return "International number starting with + and a country code"
    if not has_prefix and _context(text, *m.span()) == "BANK_ACCOUNT":
        return None
    return "10-digit Indian mobile number starting 6-9"


def _bank(text, m):
    if _context(text, *m.span()) == "BANK_ACCOUNT":
        return "9-18 digits close to a word like account or a/c"
    return None


def _card(text, m):
    context = _context(text, *m.span())
    if luhn_valid(re.sub(r"\D", "", m.group())):
        return None if context == "BANK_ACCOUNT" else "Card-length number and the Luhn checksum passes"
    return "Checksum fails, but the text calls it a card number" if context == "CARD" else None


def _needs(words, reason):
    """Accept a match only when one of these words is nearby."""
    pattern = re.compile(words, re.I)

    def validate(text, m):
        around = text[max(0, m.start() - _BEFORE):m.start()] + "\n" + text[m.end():m.end() + _AFTER]
        return reason if pattern.search(around) else None
    return validate


def _always(reason):
    return lambda text, m: reason


def _secret(text, m):
    # "password is not working" has no digit, so it is ordinary text.
    return "Follows a word like password, OTP or CVV" if re.search(r"\d", m["v"]) else None


_NOT_NAMES = set("""a an the not no wrong incorrect misspelled missing different spelled on in as of
    galat nahi nhi sahi change update edit kya kyu kaise me mein pe par ka ki ke aur ye yeh wo
    pan aadhaar aadhar kyc""".split())


def _name(text, m):
    return None if m["v"].split()[0].lower() in _NOT_NAMES else "Follows \"my name is\" or \"mera naam\""


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"
_DATE = (r"(?<![\w/-])(?:\d{1,2}[/.-]\d{1,2}[/.-](?:\d{4}|\d{2})|(?:19|20)\d{2}[/-]\d{1,2}[/-]\d{1,2}"
         r"|\d{1,2}(?:st|nd|rd|th)? " + _MONTH + r",? \d{4}|" + _MONTH + r" \d{1,2}(?:st|nd|rd|th)?,? \d{4})(?![\w/-])")
_INTRO = r"\b(?i:my (?:full )?name is|mera (?:pura )?na{1,3}m)\s{1,3}"

# Repeats are bounded ({0,3}, not *) so that hostile input cannot make a pattern crawl.
# If a pattern has a group called "v", only that part is masked.
DETECTORS = [
    ("SECRET", re.compile(
        r"\b(?:AKIA[A-Z0-9]{16}|AIza[\w-]{30,}|AQ\.[\w-]{30,}|gh[pousr]_\w{30,}|sk-[\w-]{20,}"
        r"|eyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{5,})"), _always("Has the shape of a known API key or token")),
    ("SECRET", re.compile(
        r"\b(?:password|passwd|pwd|passcode|api[ _-]?key|secret|token)\s{0,3}(?:is\b|[:=])\s{0,3}"
        r"(?P<v>[^\s\[\]]{3,}?)(?=[.,;!?]*(?:[\s\[\]]|$))", re.I), _secret),
    ("SECRET", re.compile(
        r"\b(?:otp|cvv|cvc|mpin|(?:upi|atm) pin)\b\s{0,3}(?:is\b|no\b\.?|hai\b)?\s{0,3}[:=-]?\s{0,3}(?P<v>\d{3,8})(?!\w)", re.I), _secret),
    ("EMAIL", re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}(?![\w-])"), _email),
    ("UPI", re.compile(r"(?<![\w.-])[\w.-]{2,}@[A-Za-z][A-Za-z0-9]{1,}(?![\w-])(?!\.\w)"), _upi),
    ("PAN", re.compile(r"(?<![A-Za-z0-9])[A-Z]{5}[ -]?\d{4}[ -]?[A-Z](?![A-Za-z0-9])", re.I), _pan),
    ("DRIVING_LICENCE", re.compile(
        r"(?<![A-Za-z0-9])[A-Z]{2}[ -]?\d{2}[ -]?(?:19|20)\d{2}[ -]?\d{7}(?![A-Za-z0-9])", re.I),
        _always("Matches the Indian driving licence format")),
    ("PASSPORT", re.compile(r"(?<![A-Za-z0-9])[A-Z][ -]?\d{7}(?![A-Za-z0-9])", re.I),
        _needs(r"passport|पासपोर्ट", "One letter and 7 digits close to the word passport")),
    ("VOTER_ID", re.compile(r"(?<![A-Za-z0-9])[A-Z]{3}[ -]?\d{7}(?![A-Za-z0-9])", re.I),
        _needs(r"\b(?:voter|epic|election)\b", "3 letters and 7 digits close to the word voter")),
    ("DATE_OF_BIRTH", re.compile(_DATE, re.I),
        _needs(r"\b(?:dob|d\.o\.b|born|birth|birthday|birthdate|janam|janm)\b|जन्म", "A date close to a word like DOB or born")),
    ("IP_ADDRESS", re.compile(
        r"(?<![\w.])(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)(?!\w|\.\d)"),
        _always("Four numbers from 0 to 255, separated by dots")),
    ("CARD", re.compile(
        r"(?<!\w)(?<!\+)(?:[2-6]\d{3}(?:[ -]?\d{4}){3}|3[47]\d{2}[ -]?\d{6}[ -]?\d{5})(?!\w)(?![ -]\d)"), _card),
    ("PHONE", re.compile(r"(?<![\w+])\+(?! ?91)[1-9]\d{0,2}(?:[ -]?\(?\d\)?){7,12}(?!\w)"), _phone),
    ("AADHAAR", re.compile(r"(?<!\w)(?<!\+)\d{4}[ -]{0,2}\d{4}[ -]{0,2}\d{4}(?!\w)(?![ -]\d{4}(?!\d))"), _aadhaar),
    ("PHONE", re.compile(
        r"(?:(?<!\w)(?:\+ ?91|0091|91|0)[ -]{0,2}|(?<!\w))"
        r"[6-9](?:\d{9}|\d{4}[ -]\d{5}|\d{2}[ -]\d{3}[ -]\d{4}|\d{3}[ -]\d{3}[ -]\d{3}|\d(?:[ -]\d\d){4})(?!\w)"), _phone),
    ("BANK_ACCOUNT", re.compile(r"(?<!\w)\d(?:[ -]?\d){8,17}(?!\w)"), _bank),
    ("NAME", re.compile(_INTRO + r"(?P<v>[A-Z][\w']+(?: [A-Z][\w']+){0,2})"), _name),
    ("NAME", re.compile(_INTRO + r"(?P<v>[a-z]{1,30}(?: [a-z]{1,30}){0,2}?)(?=\s{1,3}(?:hai|he|h|and|aur)\b|\s{0,3}(?:[,.!?\n]|$))"), _name),
    ("NAME", re.compile(r"(?<!\w)(?i:(?:full |customer )?name)\s{0,3}:\s{0,3}(?P<v>[A-Z][\w']+(?: [A-Z][\w']+){0,2})"), _name),
    ("NAME", re.compile(r"मेरा नाम (?P<v>[\u0900-\u097F]+)"), _name),
]


def detect(text: str) -> List[Finding]:
    norm = _normalise(text)
    found: List[Finding] = []
    for kind, pattern, validate in DETECTORS:
        for m in pattern.finditer(norm):
            start, end = m.span("v" if "v" in pattern.groupindex else 0)
            if any(start < f.end and f.start < end for f in found):
                continue
            reason = validate(norm, m)
            if reason:
                found.append(Finding(start, end, kind, reason))
    return sorted(found)


def _replace(text: str, findings: List[Finding]) -> str:
    parts, pos = [], 0
    for f in findings:
        parts += [text[pos:f.start], f"[{f.type}_MASKED]"]
        pos = f.end
    return "".join(parts + [text[pos:]])


def mask(text: str) -> MaskResult:
    findings = detect(text)
    masked = _replace(text, findings)
    # Masking shortens the text, which can bring a keyword close enough to a
    # number to matter. Scan the result again until nothing new turns up.
    while True:
        extra = detect(masked)
        if not extra:
            break
        f, shift = extra[0], 0  # translate the offset back to the original text
        for known in findings:
            if known.start < f.start + shift:
                shift += (known.end - known.start) - len(f"[{known.type}_MASKED]")
        findings = sorted(findings + [f._replace(start=f.start + shift, end=f.end + shift)])
        masked = _replace(text, findings)
    counts: Dict[str, int] = {}
    for f in findings:
        counts[f.type] = counts.get(f.type, 0) + 1
    return MaskResult(masked, findings, counts)
