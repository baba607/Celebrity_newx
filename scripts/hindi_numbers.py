#!/usr/bin/env python3
"""Hindi number-speaking rules (Rahasya §7) — spoken text only.

1100-1999 are spoken in "sau" style (1213 = "बारह सौ तेरह"),
2000+ in "hazaar" style (2012 = "दो हज़ार बारह").
Inside a larger number the remainder follows the normal pattern
(1,01,213 = "एक लाख एक हज़ार दो सौ तेरह").
₹ -> "रुपये", % -> "प्रतिशत".
Captions always keep the original digits — only TTS text is converted.
"""
import re

_ONES = ["", "एक", "दो", "तीन", "चार", "पाँच", "छह", "सात", "आठ", "नौ",
         "दस", "ग्यारह", "बारह", "तेरह", "चौदह", "पंद्रह", "सोलह",
         "सत्रह", "अठारह", "उन्नीस"]
_TENS = ["", "", "बीस", "तीस", "चालीस", "पचास", "साठ", "सत्तर", "अस्सी", "नब्बे"]
_TENS_ONES = {
    21: "इक्कीस", 22: "बाईस", 23: "तेईस", 24: "चौबीस", 25: "पच्चीस",
    26: "छब्बीस", 27: "सत्ताईस", 28: "अट्ठाईस", 29: "उनतीस",
    31: "इकतीस", 32: "बत्तीस", 33: "तैंतीस", 34: "चौंतीस", 35: "पैंतीस",
    36: "छत्तीस", 37: "सैंतीस", 38: "अड़तीस", 39: "उनतालीस",
    41: "इकतालीस", 42: "बयालीस", 43: "तैंतालीस", 44: "चौवालीस",
    45: "पैंतालीस", 46: "छियालीस", 47: "सैंतालीस", 48: "अड़तालीस",
    49: "उनचास", 51: "इक्यावन", 52: "बावन", 53: "तिरपन", 54: "चौवन",
    55: "पचपन", 56: "छप्पन", 57: "सत्तावन", 58: "अट्ठावन", 59: "उनसठ",
    61: "इकसठ", 62: "बासठ", 63: "तिरसठ", 64: "चौंसठ", 65: "पैंसठ",
    66: "छियासठ", 67: "सड़सठ", 68: "अड़सठ", 69: "उनहत्तर",
    71: "इकहत्तर", 72: "बहत्तर", 73: "तिहत्तर", 74: "चौहत्तर",
    75: "पचहत्तर", 76: "छिहत्तर", 77: "सतहत्तर", 78: "अठहत्तर",
    79: "उनासी", 81: "इक्यासी", 82: "बयासी", 83: "तिरासी", 84: "चौरासी",
    85: "पचासी", 86: "छियासी", 87: "सत्तासी", 88: "अट्ठासी", 89: "नवासी",
    91: "इक्यानवे", 92: "बानवे", 93: "तिरानवे", 94: "चौरानवे",
    95: "पचानवे", 96: "छियानवे", 97: "सत्तानवे", 98: "अट्ठानवे",
    99: "निन्यानवे",
}


def _under_100(n):
    if n < 20:
        return _ONES[n]
    if n in _TENS_ONES:
        return _TENS_ONES[n]
    return (_TENS[n // 10] + " " + _ONES[n % 10]).strip()


def _under_1000(n):
    if n < 100:
        return _under_100(n)
    hundreds, rest = n // 100, n % 100
    out = _ONES[hundreds] + " सौ"
    if rest:
        out += " " + _under_100(rest)
    return out


def _normal(n):
    """Indian-system number -> Hindi words, normal (hazaar) pattern."""
    if n == 0:
        return "शून्य"
    if n < 0:
        return "ऋणात्मक " + _normal(-n)
    if n < 1000:
        return _under_1000(n)
    if n < 100000:  # thousands: 1,213 -> "एक हज़ार दो सौ तेरह"
        thou, rest = n // 1000, n % 1000
        out = _under_1000(thou) + " हज़ार"
        if rest:
            out += " " + _under_1000(rest)
        return out
    if n < 10000000:  # lakhs — remainder follows the NORMAL pattern
        lakh, rest = n // 100000, n % 100000
        out = _under_1000(lakh) + " लाख"
        if rest:
            out += " " + _normal(rest)
        return out
    crore, rest = n // 10000000, n % 10000000
    out = _under_1000(crore) + " करोड़"
    if rest:
        out += " " + _normal(rest)
    return out


def number_to_hindi_words(n):
    """Indian-system number -> Hindi words, sau/hazaar rules applied.

    Standalone 1100-1999 only: sau style (1213 = "बारह सौ तेरह").
    Inside a larger number the remainder follows the normal pattern
    (1,01,213 = "एक लाख एक हज़ार दो सौ तेरह").
    """
    if 1100 <= n <= 1999:
        hundreds, rest = n // 100, n % 100
        out = _under_100(hundreds) + " सौ"
        if rest:
            out += " " + _under_100(rest)
        return out
    return _normal(n)


_NUM_RE = re.compile(r"\d[\d,]*")


def convert_for_tts(text):
    """Convert digits/₹/% in narration text to spoken Hindi words."""
    text = text.replace("₹", " रुपये ").replace("%", " प्रतिशत ")

    def repl(m):
        raw = m.group(0).replace(",", "")
        try:
            return number_to_hindi_words(int(raw))
        except ValueError:
            return raw

    return _NUM_RE.sub(repl, text)


if __name__ == "__main__":
    for n in (1213, 2012, 101213, 1100, 1999, 2000, 75, 50000):
        print(n, "->", number_to_hindi_words(n))
    print(convert_for_tts("1213 रन और ₹500 करोड़, 25% बढ़त।"))
