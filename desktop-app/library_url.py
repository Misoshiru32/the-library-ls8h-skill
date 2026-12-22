#!/usr/bin/env python3
"""Reverse-engineered URL codec for https://the-library.ls8h.com/

Mechanism (from the public client-side script of the prefix-link tool):
- Alphabet is 30 symbols: a-z . , : and space.
- A book page is 3200 chars: a pseudorandom base text seeded by the low
  base-30 digits of the 3 axis coordinates and the book id, with the
  remaining coordinate digits interleaved (added mod 30) at positions
  axis, axis+3, axis+6, ...
- The low 4 base-30 digits of each axis go into the seed, so the next
  77 digits per axis (3*77 = 231 positions) can be chosen freely:
  that is why a book can be made to start with any 231-char prefix.
- /book/<code> is base64url of: header[3] (64+len(axis0), len(axis1),
  len(axis2)), each axis zigzag coordinate little-endian, then a
  3-byte big-endian index = bookId*410 + pageNo - 1.
"""
import argparse
import base64
import hashlib
import sys
import zlib

ALPHABET = "abcdefghijklmnopqrstuvwxyz.,: "
BOOKS_PER_ROOM = 15625
CHARS_PER_PAGE = 3200
COORD_DIGITS = 4
COORD_BASE = 30 ** COORD_DIGITS
PREFIX_WINDOW = 3 * (81 - COORD_DIGITS)  # 231
TEXT_HASH_MODULUS = BOOKS_PER_ROOM * COORD_BASE ** 3
BASE_URL = "https://the-library.ls8h.com"


# --- JS 32-bit semantics -------------------------------------------------
def to_int32(n):
    n = int(n) & 0xFFFFFFFF
    return n - 0x100000000 if n >= 0x80000000 else n


def to_uint32(n):
    return int(n) & 0xFFFFFFFF


def imul(a, b):
    return to_int32(to_uint32(a) * to_uint32(b))


def mix32(n):
    n = imul(to_int32(n) ^ (to_uint32(n) >> 15), to_int32(n) | 1)
    n = to_int32(n) ^ to_int32(n + imul(to_int32(n) ^ (to_uint32(n) >> 7),
                                         to_int32(n) | 61))
    return to_uint32(to_int32(n) ^ (to_uint32(n) >> 14))


def seeded_random(seed):
    state = seed

    def rand():
        nonlocal state
        state += 1831565813
        return mix32(state) / 4294967296

    return rand


def char_stream(seed_digits, page_no):
    h = 0
    for digit in seed_digits:
        h = to_uint32(imul(h, 31) + digit)
    rand = seeded_random(to_int32(h) ^ imul(page_no, 13171))
    while True:
        yield int(rand() * 30)


# --- coordinates ---------------------------------------------------------
def zigzag(n):
    return -2 * n - 1 if n < 0 else 2 * n


def unzigzag(n):
    return -(n + 1) // 2 if n % 2 else n // 2


def page_text(coords, book_id, page_no=1):
    encoded = [zigzag(c) for c in coords]
    seed = book_id * 36 * 180 * 216
    seed_digits = []
    for _ in range(7):
        seed_digits.append(seed % 30)
        seed //= 30
    high = []
    for axis in range(3):
        low = encoded[axis] % COORD_BASE
        high.append(encoded[axis] // COORD_BASE)
        for _ in range(COORD_DIGITS):
            seed_digits.append(low % 30)
            low //= 30
    stream = char_stream(seed_digits, page_no)
    chars = [next(stream) for _ in range(CHARS_PER_PAGE)]
    for axis in range(3):
        value = high[axis]
        offset = axis
        while offset < CHARS_PER_PAGE and value != 0:
            chars[offset] = (chars[offset] + value % 30) % 30
            offset += 3
            value //= 30
    return "".join(ALPHABET[c] for c in chars)


# --- prefix -> book ------------------------------------------------------
def normalize(text, limit=232):
    out = []
    for ch in text:
        cp = ord(ch)
        if cp == 0x3000:
            ch = " "
        elif 0xFF01 <= cp <= 0xFF5E:
            ch = chr(cp - 65248)
        if "A" <= ch <= "Z":
            ch = ch.lower()
        if ch in ALPHABET:
            out.append(ch)
        if len(out) >= limit:
            break
    return "".join(out)


def hash_text(text):
    value = 1
    for ch in text:
        value = (value * 31 + ALPHABET.index(ch)) % TEXT_HASH_MODULUS
    return value


def compact_position(coords, book_id, page_no=1):
    header = [64, 0, 0]
    body = bytearray()
    for axis in range(3):
        value = zigzag(coords[axis])
        while value != 0:
            body.append(value & 0xFF)
            value >>= 8
            header[axis] += 1
    index = book_id * 410 + page_no - 1
    body += bytes([(index >> 16) & 0xFF, (index >> 8) & 0xFF, index & 0xFF])
    raw = bytes(header) + bytes(body)
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def make_book_starting_with(text):
    text = normalize(text, limit=len(text) + 1)
    if not text:
        raise ValueError("no usable characters")
    if len(text) > CHARS_PER_PAGE:
        raise ValueError(f"prefix too long: {len(text)} > {CHARS_PER_PAGE}")
    value = hash_text(text)
    book_id = value % BOOKS_PER_ROOM
    value //= BOOKS_PER_ROOM
    low = []
    for _ in range(3):
        low.append(value % COORD_BASE)
        value //= COORD_BASE
    reference = page_text([unzigzag(x) for x in low], book_id, 1)
    digits = [0, 0, 0]
    # The original tool always fills the full 231-char window (using the
    # reference page's chars at 231+offset beyond the input), which makes
    # every code 208 chars. For longer prefixes we keep filling digits
    # past the window; the header byte caps axis lengths at 191/255/255
    # bytes, which limits how far this compact form can reach.
    window = max(PREFIX_WINDOW, len(text))
    for offset in range(window - 1, -1, -1):
        if offset >= len(text):
            delta = (ALPHABET.index(reference[PREFIX_WINDOW + offset])
                     if offset < PREFIX_WINDOW else 0)
        else:
            delta = (ALPHABET.index(text[offset])
                     - ALPHABET.index(reference[offset])) % 30
        axis = offset % 3
        digits[axis] = digits[axis] * 30 + delta
    coords = [unzigzag(digits[a] * COORD_BASE + low[a]) for a in range(3)]
    lengths = [max(0, (zigzag(c).bit_length() + 7) // 8) for c in coords]
    # The site's compact /book/ parser caps each axis at 50 bytes and the
    # whole code at 212 chars; longer prefixes need the vector form.
    if any(n > 50 for n in lengths):
        raise ValueError(
            f"coordinate too large for compact form: axis byte lengths "
            f"{lengths} (cap 50 each); prefix over ~231 chars needs the "
            f"vector (#v1) form")
    actual = page_text(coords, book_id, 1)
    if not actual.startswith(text):
        raise AssertionError("prefix mismatch")
    code = compact_position(coords, book_id, 1)
    return {"text": text, "coords": coords, "book_id": book_id,
            "code": code, "url": f"{BASE_URL}/book/{code}", "page": actual}


# --- book code -> text ---------------------------------------------------
def parse_book_code(code):
    raw = base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))
    if len(raw) < 6:
        raise ValueError("code too short")
    lengths = [raw[0] - 64, raw[1], raw[2]]
    if any(n < 0 or n > 50 for n in lengths) \
            or 3 + sum(lengths) + 3 != len(raw):
        raise ValueError(f"unexpected layout: header={list(raw[:3])} "
                         f"lengths={lengths} total={len(raw)}")
    pos = 3
    coords = []
    for axis in range(3):
        value = int.from_bytes(raw[pos:pos + lengths[axis]], "little")
        pos += lengths[axis]
        coords.append(unzigzag(value))
    index = int.from_bytes(raw[pos:pos + 3], "big")
    book_id, page0 = divmod(index, 410)
    if book_id >= BOOKS_PER_ROOM:
        raise ValueError(f"book_id out of range: {book_id}")
    return coords, book_id, page0 + 1


def decode_book_url(url_or_code, page_no=None):
    code = url_or_code.rstrip("/").split("/")[-1].split("#")[0].split("?")[0]
    coords, book_id, link_page = parse_book_code(code)
    page_no = page_no or link_page
    if not 1 <= page_no <= 410:
        raise ValueError(f"page out of range: {page_no}")
    # vector_page_text with no digits applies the per-page axis-digit
    # skipping the site uses; plain page_text is only correct on page 1.
    return {"coords": coords, "book_id": book_id, "page_no": page_no,
            "page": vector_page_text(coords, book_id, page_no)}


# --- shared helpers ------------------------------------------------------
AXIS_HEAD_LIMITS = [36, 180, 216]
MAX_DIGITS = 3 * (437331 - 18)          # 1311939
MAX_TEXT = 410 * CHARS_PER_PAGE - 19    # last 19 chars are a derived tail


def b64url_encode(raw):
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def b64url_decode(code):
    return base64.urlsafe_b64decode(code + "=" * (-len(code) % 4))


def pack5(indices):
    out = bytearray()
    acc = 0
    bits = 0
    for idx in indices:
        acc = (acc << 5) | idx
        bits += 5
        while bits >= 8:
            bits -= 8
            out.append((acc >> bits) & 0xFF)
        acc &= (1 << bits) - 1
    if bits:
        out.append((acc << (8 - bits)) & 0xFF)
    return bytes(out)


def unpack5(raw, count):
    indices = []
    acc = 0
    bits = 0
    pos = 0
    while len(indices) < count:
        while bits < 5:
            acc = (acc << 8) | raw[pos]
            pos += 1
            bits += 8
        bits -= 5
        indices.append((acc >> bits) & 0x1F)
        acc &= (1 << bits) - 1
    return indices


def residual_digits(coords, book_id, head=(0, 0, 0)):
    """19 seed digits: 7 from id/head, then low 4 base-30 digits per axis."""
    i = book_id
    for axis in range(3):
        i = i * AXIS_HEAD_LIMITS[axis] + head[axis]
    r = []
    for _ in range(7):
        r.append(i % 30)
        i //= 30
    quotients = []
    for axis in range(3):
        e = zigzag(coords[axis])
        for _ in range(COORD_DIGITS):
            r.append(e % 30)
            e //= 30
        quotients.append(e)
    return r, quotients


def stream_values(r, page_no, count=CHARS_PER_PAGE):
    stream = char_stream(r, page_no)
    return [next(stream) for _ in range(count)]


def vector_page_text(coords, book_id, page_no, head=(0, 0, 0),
                     digits=(), start=0):
    r, quotients = residual_digits(coords, book_id, head)
    count = CHARS_PER_PAGE if page_no < 410 else CHARS_PER_PAGE - 19
    stream = stream_values(r, page_no, count)
    base = (page_no - 1) * CHARS_PER_PAGE
    chars = []
    for f in range(count):
        u = base + f - 42
        digit = digits[u - start] if start <= u < start + len(digits) else 0
        chars.append((stream[f] + digit) % 30)
    for axis in range(3):
        value = quotients[axis]
        # digit index for global offset g (page-local f, f % 3 == axis)
        # is floor(g / 3) - COORD_DIGITS relative to the quotient; for
        # canonical positions this only touches page 1, f <= 41 (vector)
        # or f <= 230 (normal coordinates).
        k = 0
        f = axis
        while f < count and value:
            skip = (base + f) // 3 - k
            if skip > 0:
                value //= 30 ** skip
                k += skip
                if not value:
                    break
            chars[f] = (chars[f] + value % 30) % 30
            value //= 30
            k += 1
            f += 3
    text = "".join(ALPHABET[c] for c in chars)
    if page_no == 410:
        text += "".join(ALPHABET[(r[h] + h * 7 + 16) % 30]
                        for h in range(19))
    return text


# --- vector form (#v1 fragment) ------------------------------------------
def yo_pack(head, digits, start):
    header = bytes([head[0], head[1], head[2]]) \
        + start.to_bytes(3, "big") + len(digits).to_bytes(3, "big")
    return header + pack5(digits)


def vector_key(pack):
    return b64url_encode(hashlib.sha256(pack).digest())


def pack_low_coords(coords):
    values = [zigzag(c) for c in coords]
    chars = []
    while True:
        chars.append(
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789-_"
            [(values[0] & 3) | ((values[1] & 3) << 2)
             | ((values[2] & 3) << 4)])
        values = [v >> 2 for v in values]
        if not any(values):
            return "".join(chars)


def unpack_low_coords(text):
    values = [0, 0, 0]
    alphabet = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ"
                "abcdefghijklmnopqrstuvwxyz0123456789-_")
    for ch in reversed(text):
        idx = alphabet.index(ch)
        for axis in range(3):
            values[axis] = values[axis] * 4 + ((idx >> (2 * axis)) & 3)
    return [unzigzag(v) for v in values]


def deflate_fflate(inner):
    """Raw DEFLATE byte-identical to the site's fflate level 6.

    The site regenerates z-payload links and requires an exact match,
    so zlib output (a valid but different deflate stream) is rejected.
    Returns None when node/fflate is unavailable.
    """
    import os
    import subprocess
    module = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "node-deps", "node_modules", "fflate")
    if not os.path.isdir(module):
        return None
    script = (
        "const {deflateSync}=require(process.argv[1]);"
        "const chunks=[];process.stdin.on('data',c=>chunks.push(c));"
        "process.stdin.on('end',()=>{"
        "const inner=new Uint8Array(Buffer.concat(chunks));"
        "process.stdout.write(Buffer.from(deflateSync(inner,{level:6})));"
        "});")
    try:
        result = subprocess.run(["node", "-e", script, module],
                                input=inner, capture_output=True,
                                timeout=120)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return result.stdout if result.returncode == 0 else None


def make_vector_book(text, book_id=0, head=(0, 0, 0), payload="auto"):
    """Book whose text starts with `text`, up to a whole book.

    First 42 chars are encoded in the low coordinates, the rest in the
    vector digit string carried by the #v1 payload.
    """
    text = normalize(text, limit=len(text) + 1)
    if not text:
        raise ValueError("no usable characters")
    if len(text) > MAX_TEXT:
        raise ValueError(f"text too long: {len(text)} > {MAX_TEXT}")
    indices = [ALPHABET.index(c) for c in text]

    def build(head):
        r, _ = residual_digits([0, 0, 0], book_id, head)
        # axis low-4 digits are zero by construction, so r is final
        first_stream = stream_values(r, 1)
        coords = []
        for axis in range(3):
            value = 0
            for k, pos in enumerate(range(axis, 42, 3)):
                if pos < len(indices):
                    delta = (indices[pos] - first_stream[pos]) % 30
                    value += delta * 30 ** (COORD_DIGITS + k)
            coords.append(unzigzag(value))
        digits = []
        streams = {1: first_stream}
        for offset in range(42, len(indices)):
            page_no = offset // CHARS_PER_PAGE + 1
            if page_no not in streams:
                streams[page_no] = stream_values(r, page_no)
            digits.append((indices[offset]
                           - streams[page_no][offset % CHARS_PER_PAGE])
                          % 30)
        start = 0
        while digits and digits[0] == 0:
            digits.pop(0)
            start += 1
        while digits and digits[-1] == 0:
            digits.pop()
        return coords, digits, start

    coords, digits, start = build(head)
    if not any(head) and start + len(digits) <= 192:
        # A digit string this short would fold into a normal coordinate,
        # which the site rejects in vector form. A nonzero head makes it
        # non-foldable; this covers the 232-234 char gap above the
        # compact form's 231-char window.
        head = (1, 0, 0)
        coords, digits, start = build(head)
    if not digits:
        start = 0
    pack = yo_pack(head, digits, start)
    key = vector_key(pack)
    index = book_id * 410  # page 1
    book_code = (f"@{key}.{pack_low_coords(coords)}."
                 f"{b64url_encode(index.to_bytes(3, 'big'))}")
    # z payload: header + masked digits; masked digit == desired char
    # index, because digit = desired - stream and mask adds stream back.
    masked = bytes(indices[42 + start:42 + start + len(digits)])
    inner = pack[:9] + masked
    compressed = deflate_fflate(inner)
    if payload == "p" or compressed is None or (
            payload == "auto" and len(compressed) >= len(pack)):
        if payload == "z" and compressed is None:
            raise RuntimeError(
                "z payload needs node + fflate (node-deps/); "
                "the site rejects other deflate streams because it "
                "regenerates the link and requires an exact match")
        payload_text = "p" + b64url_encode(pack)
    else:
        payload_text = "z" + b64url_encode(compressed)
    url = f"{BASE_URL}/#v1={book_code}~{payload_text}"
    return {"text": text, "coords": coords, "book_id": book_id,
            "head": head, "digits": digits, "start": start, "key": key,
            "url": url}


def decode_vector_url(url, page_no=None):
    fragment = url.split("#v1=", 1)[1]
    if "~" not in fragment:
        raise ValueError(
            "キーだけでは本文は復元できません。"
            "#v1=...~... の共有リンク全体が必要です")
    book_code, payload_text = fragment.split("~", 1)
    parts = book_code.split(".")
    if len(parts) not in (2, 3) or not parts[0].startswith("@"):
        raise ValueError(f"未対応の本コード形式です: {book_code[:60]}")
    key = parts[0][1:]
    coords = unpack_low_coords(parts[1])
    ai = 30 ** 18 // 2
    if any(not -ai <= c < ai for c in coords):
        raise ValueError("低位座標が範囲外です")
    book_id, page0, range_ = 0, 0, None
    if len(parts) == 3:
        raw_index = b64url_decode(parts[2])
        if len(raw_index) == 3:
            index = int.from_bytes(raw_index, "big")
        elif len(raw_index) == 6:  # quote form: index + range
            index = int.from_bytes(raw_index[:3], "big")
            value = int.from_bytes(raw_index[3:], "big")
            range_ = [value // 4096, value % 4096]
        else:
            raise ValueError("index部分の長さが不正です")
        book_id, page0 = divmod(index, 410)
        if book_id >= BOOKS_PER_ROOM:
            raise ValueError(f"book_id out of range: {book_id}")
    kind, body = payload_text[0], payload_text[1:]
    if kind == "p":
        pack = b64url_decode(body)
        head = list(pack[0:3])
        start = int.from_bytes(pack[3:6], "big")
        length = int.from_bytes(pack[6:9], "big")
        digits = unpack5(pack[9:], length)
    elif kind == "z":
        inner = zlib.decompress(b64url_decode(body), -15)
        head = list(inner[0:3])
        start = int.from_bytes(inner[3:6], "big")
        length = int.from_bytes(inner[6:9], "big")
        masked = inner[9:9 + length]
        r, _ = residual_digits(coords, book_id, head)
        digits = []
        streams = {}
        for h in range(length):
            offset = 42 + start + h
            page_no = offset // CHARS_PER_PAGE + 1
            if page_no not in streams:
                streams[page_no] = stream_values(r, page_no)
            digits.append((masked[h]
                           - streams[page_no][offset % CHARS_PER_PAGE])
                          % 30)
        pack = yo_pack(head, digits, start)
    else:
        raise ValueError(f"unknown payload kind {kind!r}")
    if any(head[a] >= AXIS_HEAD_LIMITS[a] for a in range(3)) \
            or start + length > MAX_DIGITS \
            or any(d >= 30 for d in digits) \
            or (digits and (digits[0] == 0 or digits[-1] == 0)):
        raise ValueError("桁列が正規形の条件を満たしていません")
    if vector_key(pack) != key:
        raise ValueError("key does not match payload")
    page_no = page_no or page0 + 1
    if not 1 <= page_no <= 410:
        raise ValueError(f"page out of range: {page_no}")
    return {"coords": coords, "book_id": book_id, "page_no": page_no,
            "head": head, "digits": digits, "start": start, "key": key,
            "range": range_,
            "page": vector_page_text(coords, book_id, page_no, head,
                                     digits, start)}


def full_book_text(coords, book_id, head=(0, 0, 0), digits=(), start=0):
    return "".join(
        vector_page_text(coords, book_id, page_no, head, digits, start)
        for page_no in range(1, 411))


# --- search quote form (/quote/) -----------------------------------------
def quote_encode(text, index, page_no=1, range_=None):
    text = normalize(text, limit=len(text) + 1)
    if not 1 <= len(text) <= PREFIX_WINDOW:
        raise ValueError("quote text must be 1..231 chars")
    default_range = [index % CHARS_PER_PAGE,
                     index % CHARS_PER_PAGE + len(text)]
    if range_ is None:
        range_ = default_range
    flags = 128
    if index >= 4294967296:
        flags |= 1
    if range_ is not None:
        flags |= 2
    if page_no != 1 or (range_ is not None and list(range_) != default_range):
        flags |= 4
    raw = bytes([flags]) + (index & 0xFFFFFFFF).to_bytes(4, "big") \
        + bytes([len(text)]) + pack5([ALPHABET.index(c) for c in text])
    if flags & 4:
        raw += page_no.to_bytes(2, "big")
        if range_ is not None:
            raw += (range_[0] * 4096 + range_[1]).to_bytes(3, "big")
    return b64url_encode(raw)


def quote_decode(code):
    raw = b64url_decode(code)
    if raw[0] & 0xF8 != 128:
        raise ValueError("not a search-quote code")
    index = (raw[0] & 1) * 4294967296 + int.from_bytes(raw[1:5], "big")
    if index > 4294967297:
        raise ValueError(f"index out of range: {index}")
    length = raw[5]
    if not 1 <= length <= PREFIX_WINDOW:
        raise ValueError(f"quote text length out of range: {length}")
    expected = 6 + (5 * length + 7) // 8
    if raw[0] & 4:
        expected += 5 if raw[0] & 2 else 2
    if len(raw) != expected:
        raise ValueError(f"quote code length mismatch: "
                         f"{len(raw)} != {expected}")
    indices = unpack5(raw[6:], length)
    if any(i >= 30 for i in indices):
        raise ValueError("quote text contains digit >= 30")
    text = "".join(ALPHABET[i] for i in indices)
    page_no = 1
    range_ = [index % CHARS_PER_PAGE, index % CHARS_PER_PAGE + length]
    pos = 6 + (5 * length + 7) // 8
    if raw[0] & 4:
        page_no = int.from_bytes(raw[pos:pos + 2], "big")
        pos += 2
        if raw[0] & 2:
            value = int.from_bytes(raw[pos:pos + 3], "big")
            range_ = [value // 4096, value % 4096]
    # xf: deterministically construct the book containing the text
    o = index % COORD_BASE
    u = index // COORD_BASE
    c = u % COORD_BASE
    d = u // COORD_BASE
    book_id = d % BOOKS_PER_ROOM
    g = d // BOOKS_PER_ROOM
    coords = [unzigzag(o), unzigzag(c), unzigzag(g)]
    r, _ = residual_digits(coords, book_id)
    stream = stream_values(r, 1)
    offset = index % CHARS_PER_PAGE
    digits = []
    for x in range(PREFIX_WINDOW):
        want = ALPHABET.index(text[x]) if x < length else -1
        digits.append((want - stream[offset + x]) % 30
                      if offset + x < CHARS_PER_PAGE else 0)
    start = offset - 42
    while digits and digits[0] == 0:
        digits.pop(0)
        start += 1
    while digits and digits[-1] == 0:
        digits.pop()
    page = vector_page_text(coords, book_id, 1, (0, 0, 0), digits, start)
    return {"text": text, "index": index, "book_id": book_id,
            "page_no": page_no, "range": range_, "coords": coords,
            "digits": digits, "start": start, "page": page,
            "verified": page[offset:offset + length] == text}


def _romaji(text):
    """Japanese -> romaji, re-execing into .venv-romaji if needed."""
    import os
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    try:
        from romaji import to_romaji
        return to_romaji(text)
    except ImportError:
        venv_python = os.path.join(
            os.path.dirname(os.path.abspath(__file__)),
            ".venv-romaji", "bin", "python")
        if os.path.exists(venv_python) and \
                os.path.abspath(sys.executable) != \
                os.path.abspath(venv_python):
            os.execv(venv_python,
                     [venv_python, os.path.abspath(__file__)]
                     + sys.argv[1:])
        raise


def _dropped_chars(text):
    """Characters normalize() would silently drop."""
    kept = []
    dropped = []
    for ch in text:
        cp = ord(ch)
        c = ch
        if cp == 0x3000:
            c = " "
        elif 0xFF01 <= cp <= 0xFF5E:
            c = chr(cp - 65248)
        if "A" <= c <= "Z":
            c = c.lower()
        if c in ALPHABET:
            kept.append(c)
        elif not ch.isspace():
            dropped.append(ch)
    return "".join(kept), dropped


def _decode_any(url, page_no=None):
    """Dispatch over every link form the site shares."""
    import re
    if url.startswith("http") and "the-library.ls8h.com" not in url:
        raise ValueError(
            "図書館以外のURLです。短縮リンクなら、先に展開して"
            "the-library.ls8h.com のURLにしてから渡してください")
    if "#v1=" in url:
        result = decode_vector_url(url, page_no=page_no)
        result["form"] = "vector"
        return result
    code = url.rstrip("/").split("/")[-1].split("#")[0].split("?")[0]
    if code.startswith("@"):
        raise ValueError(
            "キーだけでは本文は復元できません。"
            "#v1=...~... の共有リンク全体が必要です")
    dot = re.fullmatch(r"(-?\d+)\.(-?\d+)\.(-?\d+)\.(\d+)\.(\d+)"
                       r"(?:~(\d+)-(\d+))?", code)
    if dot:
        coords = [int(dot.group(i)) for i in (1, 2, 3)]
        book_id = int(dot.group(4))
        link_page = int(dot.group(5))
        if book_id >= BOOKS_PER_ROOM or not 1 <= link_page <= 410:
            raise ValueError("book_id/page が範囲外です")
        page_no = page_no or link_page
        return {"form": "dot", "coords": coords, "book_id": book_id,
                "page_no": page_no, "head": (0, 0, 0), "digits": [],
                "start": 0,
                "page": vector_page_text(coords, book_id, page_no)}
    raw = b64url_decode(code)
    if raw and raw[0] & 0xF8 == 128:
        result = quote_decode(code)
        result["form"] = "quote"
        result["head"] = (0, 0, 0)
        return result
    result = decode_book_url(url, page_no=page_no)
    result["form"] = "compact"
    result["head"] = (0, 0, 0)
    result["digits"] = []
    result["start"] = 0
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_enc = sub.add_parser("encode", help="text -> book URL "
                           "(compact up to 231 chars, vector beyond)")
    p_enc.add_argument("text", nargs="?", default="")
    p_enc.add_argument("--file", help="read text from file instead")
    p_enc.add_argument("--payload", choices=["auto", "p", "z"],
                       default="auto")
    p_enc.add_argument("--romaji", action="store_true",
                       help="convert Japanese text to romaji first")
    p_enc.add_argument("--out", help="write URL to file instead of stdout")
    p_enc.add_argument("--trailing-space", action=argparse.BooleanOptionalAction,
                       default=True,
                       help="append a space after the text so random "
                            "characters do not run on from the last word "
                            "(default; --no-trailing-space to disable)")
    p_rom = sub.add_parser("romaji", help="Japanese text -> romaji")
    p_rom.add_argument("text", nargs="?", default="")
    p_rom.add_argument("--file", help="read text from file instead")
    p_quo = sub.add_parser("quote", help="text + index -> /quote/ URL")
    p_quo.add_argument("text")
    p_quo.add_argument("--index", type=int, required=True)
    p_dec = sub.add_parser("decode", help="book/quote/#v1 URL -> text")
    p_dec.add_argument("url")
    p_dec.add_argument("--chars", type=int, default=320,
                       help="how many page chars to print (default 320)")
    p_dec.add_argument("--page", type=int,
                       help="page to extract (default: link's page)")
    p_dec.add_argument("--full", action="store_true",
                       help="extract the whole book (410 pages)")
    p_dec.add_argument("--out", help="write extracted text to file")
    args = parser.parse_args(argv)

    try:
        if args.cmd == "romaji":
            text = open(args.file, encoding="utf-8").read() \
                if args.file else args.text
            print(_romaji(text))
        elif args.cmd == "quote":
            code = quote_encode(args.text, args.index)
            print(f"{BASE_URL}/quote/{code}")
        elif args.cmd == "encode":
            text = open(args.file, encoding="utf-8").read() \
                if args.file else args.text
            if args.romaji:
                text = _romaji(text)
                print(f"romaji ({len(text)} chars): {text[:120]}",
                      file=sys.stderr)
            kept, dropped = _dropped_chars(text)
            if args.trailing_space and kept and not kept.endswith(" "):
                text = kept + " "
                kept = text
            if dropped:
                print(f"警告: 使えない文字を落としました: "
                      f"{''.join(sorted(set(dropped)))!r} "
                      f"({len(dropped)}文字)。日本語なら --romaji を"
                      f"付けてください", file=sys.stderr)
            if len(kept) <= PREFIX_WINDOW:
                result = make_book_starting_with(text)
                print(f"compact form, book_id={result['book_id']}",
                      file=sys.stderr)
            else:
                result = make_vector_book(text, payload=args.payload)
                print(f"vector form, digits={len(result['digits'])} "
                      f"start={result['start']} head={result['head']}",
                      file=sys.stderr)
            url = result["url"]
            if len(url) > 8000 and not args.out:
                print(f"警告: URLが{len(url)}文字あります。"
                      f"--out でファイルへ書くのが安全です",
                      file=sys.stderr)
            if args.out:
                open(args.out, "w").write(url + "\n")
                print(f"URL ({len(url)} chars) -> {args.out}",
                      file=sys.stderr)
            else:
                print(url)
        else:  # decode
            result = _decode_any(args.url, page_no=args.page)
            print(f"form={result['form']} book_id={result['book_id']} "
                  f"page={result['page_no']}", file=sys.stderr)
            if result["form"] == "quote":
                print(f"quote text={result['text']!r} "
                      f"index={result['index']} range={result['range']} "
                      f"verified={result['verified']}", file=sys.stderr)
                if not result["verified"]:
                    print("警告: 引用箇所が本文と一致しません。"
                          "コードが壊れている可能性があります",
                          file=sys.stderr)
                start, end = result["range"]
                excerpt = result["page"][max(0, start - 40):end + 40]
                print(f"引用箇所の前後: ...{excerpt}...", file=sys.stderr)
            if args.full:
                text = full_book_text(result["coords"],
                                      result["book_id"],
                                      result.get("head", (0, 0, 0)),
                                      result.get("digits", []),
                                      result.get("start", 0))
            else:
                text = result["page"][:args.chars]
            if args.out:
                open(args.out, "w", encoding="utf-8").write(text)
                print(f"text ({len(text)} chars) -> {args.out}",
                      file=sys.stderr)
            else:
                print(text)
    except (ValueError, RuntimeError) as error:
        print(f"エラー: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
