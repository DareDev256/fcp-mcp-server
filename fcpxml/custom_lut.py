"""Final Cut's built-in Custom LUT effect, written the way Final Cut writes it.

The effect is the FxPlug ``PAELUTEffect`` (uid ``FxPlug:14B39AEF-607D-42DF-98DD-DB3DD345E925``).
Its ``LUT`` param (key 3) is base64 of a small Motion (ozml) document whose
``<dataValue>`` holds the chosen LUT as text, ``"<md5>:<name>"``, inside an
NSKeyedArchiver binary plist, framed and encoded like this:

    8-byte big-endian length + b"*" + bplist, zero-padded to a multiple of 3 bytes,
    then base64 with the alphabet  * - 0-9 A-Z a-z  and no padding characters.

``<md5>`` is the id of the LUT in Final Cut's LUT repository, and it depends
only on the LUT's file name: the MD5 of the name (``"look.cube"``, extension and
case as on disk) in UTF-16LE, written as four 32-bit words in little-endian
order. Final Cut's ``PAELUTRepositoryController`` keys a LUT by
``PCMD5HashWithNSString`` of its path relative to the repository folder, and a
chosen LUT is copied into that folder under its own name. :func:`fcp_lut_id`
computes it (checked against three ids Final Cut wrote, tests/test_custom_lut.py).
Final Cut still needs the file in its repository folder, which is inside its
sandbox: a LUT never chosen there shows "Offline" until it is chosen once in any
clip's Custom LUT. After that every timeline that names it resolves, and a LUT
changed under the same file name keeps its id. The encoder here reproduces a
Final Cut 12 export byte for byte.
"""

from __future__ import annotations

import base64
import hashlib
import string
import struct
from pathlib import Path
from plistlib import UID

EFFECT_UID = "FxPlug:14B39AEF-607D-42DF-98DD-DB3DD345E925"
EFFECT_NAME = "Custom LUT"
COLOR_SPACES = {"Rec. 709": "0 (Rec. 709)"}  # the only value verified against a Final Cut export
_ALPHABET = "*-" + string.digits + string.ascii_uppercase + string.ascii_lowercase
_FACTORY = "4d0e48d84fca424d82aa98a027c6ec5c"
_FLAGS = "4295032848"


def _bplist(root) -> bytes:
    """A binary plist in CFBinaryPList's object order: root, dict keys then values, scalars uniqued."""
    objs, index = [], {}

    def key(o):
        if isinstance(o, UID):
            return ("UID", o.data)
        if isinstance(o, (str, int)) and not isinstance(o, bool):
            return (type(o).__name__, o)
        return None

    def flatten(o):
        k = key(o)
        if k is not None:
            if k in index:
                return
            index[k] = len(objs)
        objs.append(o)
        if isinstance(o, dict):
            for kk in o:
                flatten(kk)
            for v in o.values():
                flatten(v)
        elif isinstance(o, list):
            for v in o:
                flatten(v)

    flatten(root)
    positions = {id(o): i for i, o in enumerate(objs)}
    ref_size = 1 if len(objs) < 256 else 2

    def ref(o) -> bytes:
        k = key(o)
        return (index[k] if k is not None else positions[id(o)]).to_bytes(ref_size, "big")

    def integer(n: int) -> bytes:
        if n < 0:
            return b"\x13" + struct.pack(">q", n)
        for size, fmt in ((0, ">B"), (1, ">H"), (2, ">I")):
            if n < 256 ** (2 ** size):
                return bytes([0x10 | size]) + struct.pack(fmt, n)
        return b"\x13" + struct.pack(">q", n)

    def header(marker: int, n: int) -> bytes:
        return bytes([marker | n]) if n < 15 else bytes([marker | 0xF]) + integer(n)

    out, offsets = bytearray(b"bplist00"), []
    for o in objs:
        offsets.append(len(out))
        if isinstance(o, UID):
            out += b"\x80" + o.data.to_bytes(1, "big")
        elif isinstance(o, bool):
            out += b"\x09" if o else b"\x08"
        elif isinstance(o, int):
            out += integer(o)
        elif isinstance(o, str):
            try:
                raw = o.encode("ascii")
                out += header(0x50, len(raw)) + raw
            except UnicodeEncodeError:
                raw = o.encode("utf-16-be")
                out += header(0x60, len(raw) // 2) + raw
        elif isinstance(o, dict):
            out += header(0xD0, len(o)) + b"".join(ref(k) for k in o) + b"".join(ref(v) for v in o.values())
        elif isinstance(o, list):
            out += header(0xA0, len(o)) + b"".join(ref(v) for v in o)
        else:
            raise TypeError(f"cannot encode {type(o).__name__}")
    table = len(out)
    offset_size = 1 if table < 256 else 2 if table < 65536 else 4
    for offset in offsets:
        out += offset.to_bytes(offset_size, "big")
    out += b"\x00" * 6 + bytes([offset_size, ref_size]) + struct.pack(">QQQ", len(objs), 0, table)
    return bytes(out)


def _oz_encode(data: bytes) -> str:
    data += b"\x00" * (-len(data) % 3)
    bits = "".join(format(b, "08b") for b in data)
    return "".join(_ALPHABET[int(bits[i:i + 6], 2)] for i in range(0, len(bits), 6))


def _oz_decode(text: str) -> bytes:
    bits = "".join(format(_ALPHABET.index(c), "06b") for c in text)
    return bytes(int(bits[i:i + 8], 2) for i in range(0, len(bits) - 7, 8))


def _archived_string(value: str) -> str:
    body = _bplist({"$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"$0": UID(1)},
                    "$objects": ["$null", value]})
    return _oz_encode(len(body).to_bytes(8, "big") + b"*" + body)


def lut_param_value(reference: str) -> str:
    """The value of the Custom LUT effect's ``LUT`` param for ``"<md5>:<name>"``."""
    ozml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE ozxmlscene>\n<ozml version="5.14">\n\n'
        f'<factory id="1" uuid="{_FACTORY}">\n\t<description>Channel</description>\n'
        '\t<manufacturer>Apple</manufacturer>\n\t<version>1</version>\n</factory>\n\n\n'
        f'<parameter name="LUT" id="3" flags="{_FLAGS}">\n\t<flags>{_FLAGS}</flags>\n'
        '\t<numberOfKeypoints>0</numberOfKeypoints>\n'
        f'\t<defaultVal>{_archived_string("")}</defaultVal>\n'
        f'\t<dataValue>{_archived_string(reference)}</dataValue>\n</parameter>\n\n</ozml>\n'
    )
    return base64.b64encode(ozml.encode("utf-8")).decode("ascii")


def lut_reference_from_param(value: str) -> str:
    """Read ``"<md5>:<name>"`` back out of a Custom LUT ``LUT`` param."""
    import plistlib
    import re
    ozml = base64.b64decode(value).decode("utf-8")
    match = re.search(r"<dataValue>(.*?)</dataValue>", ozml)
    if not match:
        raise ValueError("not a Custom LUT param")
    raw = _oz_decode(match.group(1))
    length = int.from_bytes(raw[:8], "big")
    archive = plistlib.loads(raw[9:9 + length])
    return archive["$objects"][1]


def effect_config() -> str:
    """The effect's ``effectConfig`` data: an archived {pluginVersion: 2}."""
    return base64.b64encode(_bplist({
        "$version": 100000, "$archiver": "NSKeyedArchiver", "$top": {"root": UID(1)},
        "$objects": ["$null", {"NS.keys": [UID(2)], "NS.objects": [UID(3)], "$class": UID(4)},
                     "pluginVersion", 2,
                     {"$classname": "NSMutableDictionary", "$classes": ["NSMutableDictionary", "NSDictionary", "NSObject"]}],
    })).decode("ascii")


def fcp_lut_id(file_name: str) -> str:
    """Final Cut's id for a LUT file: MD5 of its file name in UTF-16LE, as four little-endian 32-bit words."""
    if not file_name or "/" in file_name:
        raise ValueError("fcp_lut_id takes a file name, not a path")
    digest = hashlib.md5(file_name.encode("utf-16-le")).digest()
    return "".join(digest[i:i + 4][::-1].hex() for i in range(0, 16, 4))


def lut_reference(path: str, name: str | None = None) -> str:
    """``"<Final Cut's id>:<name>"`` for a .cube file: the id comes from the file name, the name defaults to its stem."""
    data = Path(path).read_bytes()
    if b"LUT_3D_SIZE" not in data and b"LUT_1D_SIZE" not in data:
        raise ValueError(f"{Path(path).name} is not a .cube LUT (no LUT_3D_SIZE / LUT_1D_SIZE)")
    label = name or Path(path).stem
    if ":" in label:
        raise ValueError("A LUT name cannot contain ':'")
    return f"{fcp_lut_id(name_on_disk(path))}:{label}"


def name_on_disk(path: str) -> str:
    """The file's name as the folder lists it. On a case-insensitive volume
    ``LOOK.CUBE`` opens ``look.cube``, but Final Cut hashes the name it copied,
    which is the one on disk."""
    import os
    import unicodedata
    p = Path(path)
    try:
        names = os.listdir(p.parent if str(p.parent) else ".")
    except OSError:
        return p.name
    if p.name in names:
        return p.name
    want = unicodedata.normalize("NFC", p.name).casefold()
    for entry in names:
        if unicodedata.normalize("NFC", entry).casefold() == want:
            return entry
    return p.name


def known_lut_ids(root) -> dict:
    """{name: id} for every Custom LUT already in the timeline.

    When one name carries several ids (old placeholders written by a tool before
    :func:`fcp_lut_id`, plus the one Final Cut wrote when it was chosen), the
    least common id wins: the placeholders are the bulk.
    """
    from collections import Counter
    seen: dict = {}
    for effect in root.iter("filter-video"):
        param = effect.find("param[@key='3']")
        if param is None or effect.get("name") != EFFECT_NAME:
            continue
        try:
            ident, _, name = lut_reference_from_param(param.get("value")).partition(":")
        except Exception:
            continue
        seen.setdefault(name, Counter())[ident] += 1
    return {name: min(ids, key=lambda i: (ids[i], i)) for name, ids in seen.items()}
