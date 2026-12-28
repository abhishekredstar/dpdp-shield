import random
import time

import pytest

from shield.pii import detect, mask, verhoeff_valid


@pytest.mark.parametrize("digits,ok", [
    ("999941057058", True), ("999971658847", True), ("999933119405", True), ("2363", True),
    ("999941057059", False), ("999941050758", False),  # one digit changed, two swapped
    ("123456789012", False),
])
def test_verhoeff(digits, ok):
    assert verhoeff_valid(digits) is ok


def test_verhoeff_catches_every_single_digit_typo():
    good = "999941057058"
    for i in range(12):
        for d in "0123456789":
            if d != good[i]:
                assert not verhoeff_valid(good[:i] + d + good[i + 1:])


@pytest.mark.parametrize("text,expected", [
    # Aadhaar
    ("999941057058", "[AADHAAR_MASKED]"),
    ("9999 4105 7058", "[AADHAAR_MASKED]"),
    ("9999-4105-7058.", "[AADHAAR_MASKED]."),
    ("९९९९ ४१०५ ७०५८", "[AADHAAR_MASKED]"),
    ("9999\u200b4105\u200b7058", "[AADHAAR_MASKED]"),
    ("ref 9999 4105 7059", "ref 9999 4105 7059"),               # bad checksum, no context
    ("aadhaar 9999 4105 7059", "aadhaar [AADHAAR_MASKED]"),     # bad checksum, named
    ("ref 199941057058", "ref 199941057058"),                   # cannot start with 1
    ("9999 4105 7058 1234", "9999 4105 7058 1234"),             # 16-digit card shape
    ("x999941057058", "x999941057058"),
    # PAN
    ("ABCPE1234F", "[PAN_MASKED]"),
    ("abcpe1234f", "[PAN_MASKED]"),
    ("PAN:ABCPE1234F,", "PAN:[PAN_MASKED],"),
    ("ABCP1234F", "ABCP1234F"),
    ("ABCPE12345", "ABCPE12345"),
    ("XABCPE1234F", "XABCPE1234F"),
    # Phone
    ("9876543210", "[PHONE_MASKED]"),
    ("+919876543210", "[PHONE_MASKED]"),
    ("+91 98765 43210", "[PHONE_MASKED]"),
    ("09876543210", "[PHONE_MASKED]"),
    ("98 76 54 32 10", "[PHONE_MASKED]"),
    ("5876543210", "5876543210"),
    ("98765432101", "98765432101"),
    ("987654321", "987654321"),
    # UPI
    ("rahul@okaxis", "[UPI_MASKED]"),
    ("9876543210@paytm", "[UPI_MASKED]"),
    ("send to rahul.k@ybl.", "send to [UPI_MASKED]."),
    ("@okaxis", "@okaxis"),
    # Bank account
    ("account 123456789", "account [BANK_ACCOUNT_MASKED]"),
    ("A/C no: 50100234567891", "A/C no: [BANK_ACCOUNT_MASKED]"),
    ("acc 9876543210", "acc [BANK_ACCOUNT_MASKED]"),            # account beats phone shape
    ("50100234567891 is my account", "[BANK_ACCOUNT_MASKED] is my account"),
    ("account 12345678", "account 12345678"),                   # 8 digits
    ("account 1234567890123456789", "account 1234567890123456789"),  # 19 digits
    ("tracking 50100234567891", "tracking 50100234567891"),
    ("account blocked, call 9876543210", "account blocked, call [PHONE_MASKED]"),
    # Email
    ("a.b+c@example.co.in", "[EMAIL_MASKED]"),
    ("write to me@example.com.", "write to [EMAIL_MASKED]."),
    ("me@", "me@"),
    # Card
    ("4111 1111 1111 1111", "[CARD_MASKED]"),
    ("378282246310005", "[CARD_MASKED]"),
    ("4111 1111 1111 1112", "4111 1111 1111 1112"),             # bad Luhn, no context
    ("credit card 4111 1111 1111 1112", "credit card [CARD_MASKED]"),
    ("41111111111111111", "41111111111111111"),                 # 17 digits
    # Passport, voter ID, driving licence
    ("passport M1234567", "passport [PASSPORT_MASKED]"),
    ("M1234567", "M1234567"),
    ("voter id abc1234567", "voter id [VOTER_ID_MASKED]"),
    ("ABC1234567", "ABC1234567"),
    ("DL MH12 20110012345", "DL [DRIVING_LICENCE_MASKED]"),
    ("MH12 18110012345", "MH12 18110012345"),                   # year 1811
    # Date of birth
    ("DOB 14/08/1998", "DOB [DATE_OF_BIRTH_MASKED]"),
    ("born on 3 March 2001.", "born on [DATE_OF_BIRTH_MASKED]."),
    ("due 14/08/2026", "due 14/08/2026"),
    # Secrets
    ("password: hunter22.", "password: [SECRET_MASKED]."),
    ("password is not working", "password is not working"),
    ("OTP 482913", "OTP [SECRET_MASKED]"),
    ("OTP 3 baar aaya", "OTP 3 baar aaya"),
    ("key " + "AKIA" + "IOSFODNN7EXAMPLE", "key [SECRET_MASKED]"),
    ("pin code 560001", "pin code 560001"),
    # Names, only when introduced
    ("my name is Asha Rao.", "my name is [NAME_MASKED]."),
    ("mera naam asha hai", "mera naam [NAME_MASKED] hai"),
    ("my name is wrong on the card", "my name is wrong on the card"),
    # IP address and foreign numbers
    ("ip 203.0.113.42", "ip [IP_ADDRESS_MASKED]"),
    ("ip 203.0.113.999", "ip 203.0.113.999"),
    ("version 4.12.3", "version 4.12.3"),
    ("+1 415-555-0132", "[PHONE_MASKED]"),
    ("+1 (415) 555-0132", "[PHONE_MASKED]"),
    # Nothing to do
    ("", ""),
    ("Rs 12,500.00 on 28/12/2026", "Rs 12,500.00 on 28/12/2026"),
])
def test_mask(text, expected):
    assert mask(text).masked == expected


def test_counts_and_offsets_survive_emoji():
    text = "🙏 9876543210 and 9123456780, rahul@ybl"
    result = mask(text)
    assert result.counts == {"PHONE": 2, "UPI": 1}
    assert text[result.findings[0].start:result.findings[0].end] == "9876543210"


def test_two_numbers_side_by_side():
    assert mask("9876543210 9999 4105 7058").masked == "[PHONE_MASKED] [AADHAAR_MASKED]"


def test_masked_text_is_stable():
    once = mask("aadhaar 9999 4105 7058, a/c 50100234567891, me@example.com").masked
    assert mask(once).masked == once


def test_keyword_that_moves_closer_after_masking():
    text = "account of a.very.long.email.address.indeed@some-long-domain.example.com is 778899001122 ok"
    result = mask(text)
    assert result.masked == "account of [EMAIL_MASKED] is [BANK_ACCOUNT_MASKED] ok"
    assert text[result.findings[1].start:result.findings[1].end] == "778899001122"


def test_random_mixtures_never_leave_detectable_pii():
    rng = random.Random(7)
    bits = ["account", "aadhaar", "call", "me@some-long-domain.example.com", "rahul@okaxis", "9876543210",
            "999941057058", "9999 4105 7059", "50100234567891", "ABCPE1234F", "hello ji", "12", ",", "🙏",
            "+91 98765 43210", "778899001122", "4111 1111 1111 1111", "passport", "M1234567",
            "my name is", "Asha Rao", "password:", "x1[y", "dob", "14/08/1998", "203.0.113.42", "+44 20 7946 0958", "a filler sentence that takes up some room"]
    for _ in range(3000):
        text = " ".join(rng.choices(bits, k=rng.randint(1, 12)))
        result = mask(text)
        assert not detect(result.masked), text
        rebuilt, pos = "", 0
        for f in result.findings:
            assert f.start >= pos, text
            rebuilt += text[pos:f.start] + f"[{f.type}_MASKED]"
            pos = f.end
        assert rebuilt + text[pos:] == result.masked


@pytest.mark.parametrize("unit", [
    " ", "9", "9 ", "a", "a.-", "a@a.", "otp ", "password: ", "my name is ", "name: Aa ", "1.1.", "+1 2 3 ",
    "1 jan ", "4111 ", "9999 ", "9876543210 ", "account 778899001122 ", "A1", "token=a1", "aadhaar 9999 4105 7059 ",
])
@pytest.mark.parametrize("prefix", ["", "otp", "password", "my name is", "name"])
def test_hostile_input_is_fast(prefix, unit):
    text = (prefix + unit * 2000)[:2000]
    start = time.perf_counter()
    mask(text)
    assert time.perf_counter() - start < 1
