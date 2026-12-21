#!/usr/bin/env python3
"""Japanese text -> readable romaji within the library's 30-char alphabet.

Uses cutlet (fugashi + UniDic) for segmentation and readings, which
handles particles (は->wa, へ->e), long vowels and word spacing well.
Run with .venv-romaji/bin/python, or via library_url.py --romaji which
re-execs into that venv automatically.
"""
import re
import sys

_DIGITS = ["rei", "ichi", "ni", "san", "yon", "go",
           "roku", "nana", "hachi", "kyuu"]
_SMALL_UNITS = ["", "juu", "hyaku", "sen"]
_BIG_UNITS = ["", "man", "oku", "chou", "kei"]


def _read_group(group):
    """Read a 4-digit group, e.g. 2026 -> nisen nijuuroku."""
    parts = []
    digits = [int(c) for c in f"{group:04d}"]
    for i, d in enumerate(digits):
        if d == 0:
            continue
        unit = _SMALL_UNITS[3 - i]
        if d == 1 and unit:
            parts.append(unit)
        elif unit == "hyaku" and d in (3, 6, 8):
            parts.append({3: "sanbyaku", 6: "roppyaku",
                          8: "happyaku"}[d])
        elif unit == "sen" and d == 3:
            parts.append("sanzen")
        else:
            parts.append(_DIGITS[d] + unit)
    return "".join(parts)


def read_number(text):
    """Integer string -> romaji reading, e.g. 2026 -> nisen nijuuroku."""
    if len(text) > 20:
        return " ".join(_DIGITS[int(c)] for c in text)
    n = int(text)
    if n == 0:
        return "rei"
    groups = []
    while n:
        groups.append(n % 10000)
        n //= 10000
    parts = []
    for i in range(len(groups) - 1, -1, -1):
        if groups[i] == 0:
            continue
        reading = _read_group(groups[i])
        if _BIG_UNITS[i]:
            if groups[i] == 1 and i == 1:
                reading = "ichiman"
            else:
                reading = f"{reading} {_BIG_UNITS[i]}"
        parts.append(reading)
    return " ".join(parts)


_PUNCT = {
    "。": ".", "、": ",", "！": ".", "!": ".", "？": ":", "?": ":",
    "：": ":", "；": ",", ";": ",", "…": ".", "・": " ",
    "「": "", "」": "", "『": "", "』": "", "（": "", "）": "",
    "(": "", ")": "", '"': "", "'": "", "〜": " ", "~": " ",
    "—": " ", "–": " ", "-": " ",
}


def to_romaji(text):
    import cutlet
    katsu = cutlet.Cutlet()
    katsu.use_foreign_spelling = False
    # paragraph breaks become sentence breaks when needed
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    converted = []
    for para in paragraphs:
        para = para.replace("\n", "")
        romaji = katsu.romaji(para)
        # numbers: 2026 -> nisen nijuuroku, 3.5 -> san ten go
        romaji = re.sub(r"\d+\.\d+",
                        lambda m: " ten ".join(
                            read_number(p) if i == 0 else
                            " ".join(_DIGITS[int(c)] for c in p)
                            for i, p in enumerate(m.group().split("."))),
                        romaji)
        romaji = re.sub(r"\d+", lambda m: read_number(m.group()), romaji)
        romaji = "".join(_PUNCT.get(c, c) for c in romaji)
        romaji = romaji.lower()
        dropped = sorted(set(re.findall(r"[^a-z.,: ]", romaji)))
        if dropped:
            print(f"警告: ローマ字化で落とした文字: {''.join(dropped)!r}",
                  file=sys.stderr)
        romaji = re.sub(r"[^a-z.,: ]", "", romaji)
        romaji = re.sub(r"\s+([.,:])", r"\1", romaji)
        romaji = re.sub(r"([.,:])(?=[a-z])", r"\1 ", romaji)
        romaji = re.sub(r" {2,}", " ", romaji).strip()
        converted.append(romaji)
    result = ""
    for para in converted:
        if result and not result.endswith((".", ",", ":")):
            result += ". "
        elif result:
            result += " "
        result += para
    return result


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    try:
        import cutlet  # noqa: F401
    except ImportError:
        import os
        venv_python = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            ".venv-romaji", "bin", "python")
        if os.path.exists(venv_python) and \
                os.path.abspath(sys.executable) != \
                os.path.abspath(venv_python):
            os.execv(venv_python,
                     [venv_python, os.path.abspath(__file__)] + argv)
        print("エラー: cutlet がありません。.venv-romaji を"
              "作ってください（SKILL.mdの環境構築参照）",
              file=sys.stderr)
        return 1
    if argv and argv[0] == "--file":
        text = open(argv[1], encoding="utf-8").read()
    elif argv:
        text = " ".join(argv)
    else:
        text = sys.stdin.read()
    print(to_romaji(text))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
