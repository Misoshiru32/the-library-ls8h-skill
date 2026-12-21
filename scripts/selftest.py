#!/usr/bin/env python3
"""Offline known-vector checks for the the-library tools.

Run after changing the tools or rebuilding the environment:
    python3 selftest.py
A failure here means the tool/environment drifted. It cannot detect
site-side changes; for that, open one generated link in a browser.
"""
import os
import sys

try:
    import cutlet  # noqa: F401
except ImportError:
    _venv = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                         ".venv-romaji", "bin", "python")
    if os.path.exists(_venv) and \
            os.path.abspath(sys.executable) != os.path.abspath(_venv):
        os.execv(_venv, [_venv, os.path.abspath(__file__)]
                 + sys.argv[1:])

from library_url import (decode_book_url, decode_vector_url,
                         make_book_starting_with, make_vector_book,
                         quote_decode, quote_encode, _decode_any)

FAILURES = []


def check(name, condition, detail=""):
    print(f"{'ok  ' if condition else 'FAIL'} {name} {detail}")
    if not condition:
        FAILURES.append(name)


# compact form: known code from the prefix-link tool
r = make_book_starting_with("the library is infinite")
check("compact known code",
      r["code"].startswith("cjIyQWiI3qe3J6oUpyL_OZ1BgSQV94b0lwGIJkBFN22qD")
      and len(r["code"]) == 208)
check("compact page starts", r["page"].startswith("the library is infinite"))

# page 2 axis-digit skipping (verified against the site 2026-12-21)
r = make_book_starting_with("merosu")
d = decode_book_url(r["url"], page_no=2)
check("compact page 2",
      d["page"].startswith("om a,p.vvyup:heyhfvdp suo:plezqhfjygwdsfgwqz"))

# the 232-234 char gap above the compact window
for n in (232, 233, 234, 300):
    text = ("hashire merosu. " * 30)[:n]
    r = make_vector_book(text, payload="p")
    d = decode_vector_url(r["url"])
    check(f"vector {n} chars", d["page"].startswith(text))

# vector roundtrip, both payloads (z needs fflate; skip if unavailable)
text = ("toshokan no oku ni aru chiisana heya de, kanojo wa furui hon "
        "wo hiraita. " * 10)[:500]
for payload in ("p", "z"):
    try:
        r = make_vector_book(text, payload=payload)
    except RuntimeError:
        print(f"skip vector {payload} (fflate unavailable)")
        continue
    d = decode_vector_url(r["url"])
    check(f"vector roundtrip {payload}", d["page"].startswith(text))

# quote form: known codes from site search
for code, want in [("gjXA4cUGYSLpUA", "merosu"),
                   ("gqhl8m4cYSLpUsAxFIG6R0TBpQGgiDNA",
                    "merosuwagekidoshita.kanarazu")]:
    q = quote_decode(code)
    check(f"quote {want[:12]}",
          q["text"] == want and q["verified"]
          and quote_encode(q["text"], q["index"], q["page_no"],
                           q["range"]) == code)

# dot form and bare quote code dispatch
d = _decode_any("https://the-library.ls8h.com/book/2.-1.1.107.1")
check("dot form", d["book_id"] == 107 and d["page"].startswith("bhvdump"))
d = _decode_any("gjXA4cUGYSLpUA")
check("bare quote code", d["form"] == "quote" and d["verified"])

# romaji (needs cutlet; skip if unavailable)
try:
    sys.path.insert(0, ".")
    from romaji import to_romaji
    out = to_romaji("走れメロス。メロスは激怒した。")
    check("romaji sample",
          out == "hashire merosu. merosu wa gekido shita.", out)
except ImportError:
    print("skip romaji (cutlet unavailable; run via library_url.py "
          "or .venv-romaji)")

print(f"\n{'all ok' if not FAILURES else 'FAILURES: ' + ', '.join(FAILURES)}")
raise SystemExit(1 if FAILURES else 0)
