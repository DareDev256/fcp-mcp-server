"""The Custom LUT effect, written byte for byte the way Final Cut 12 writes it.

FINAL_CUT_VALUE is the LUT param of a Custom LUT in a public Final Cut 12
export (github.com/ronlu-o/EditKit, fcpxml/Info.fcpxml): the LUT
"242c87f74ab51f05bb9f3e715b35bb3f:初眸".
"""

import xml.etree.ElementTree as ET

import pytest

import server
from fcpxml import clip_edits, custom_lut
from tests.test_clip_edits import CLONE, HAS_DTD, TALK_1, TALK_2, XML, call, spine

FINAL_CUT_REFERENCE = "242c87f74ab51f05bb9f3e715b35bb3f:初眸"
FINAL_CUT_VALUE = "PD94bWwgdmVyc2lvbj0iMS4wIiBlbmNvZGluZz0iVVRGLTgiPz4KPCFET0NUWVBFIG96eG1sc2NlbmU+Cjxvem1sIHZlcnNpb249IjUuMTQiPgoKPGZhY3RvcnkgaWQ9IjEiIHV1aWQ9IjRkMGU0OGQ4NGZjYTQyNGQ4MmFhOThhMDI3YzZlYzVjIj4KCTxkZXNjcmlwdGlvbj5DaGFubmVsPC9kZXNjcmlwdGlvbj4KCTxtYW51ZmFjdHVyZXI+QXBwbGU8L21hbnVmYWN0dXJlcj4KCTx2ZXJzaW9uPjE8L3ZlcnNpb24+CjwvZmFjdG9yeT4KCgo8cGFyYW1ldGVyIG5hbWU9IkxVVCIgaWQ9IjMiIGZsYWdzPSI0Mjk1MDMyODQ4Ij4KCTxmbGFncz40Mjk1MDMyODQ4PC9mbGFncz4KCTxudW1iZXJPZktleXBvaW50cz4wPC9udW1iZXJPZktleXBvaW50cz4KCTxkZWZhdWx0VmFsPioqKioqKioqKjZVZU1iLWdPTEJvQTExSSpFNjEtKkk0LWtkTTc1TlpRYkJkUHF0Tjc0M21NcVZkUmFKbUowRm9Qci1NNzR4V09hSlhSNUFHKio0NGMzd0Uxb3RIR3FKdE5LRi1RYUJjT0xOWlFoMjYwSjZZQTYqLWNVZ0FKR0ZpUktsZ0kqVUY0V0VkQVhSN0gyeEZKM2MqKioqKioqKi0qRSoqKioqKioqKkIqKioqKioqKioqKioqKioqKioqKktrKio8L2RlZmF1bHRWYWw+Cgk8ZGF0YVZhbHVlPioqKioqKioqKkIqZU1iLWdPTEJvQTExSSpFNjEtKkk0LWtkTTc1TlpRYkJkUHF0Tjc0M21NcVZkUmFKbUowRm9Qci1NNzR4V09hSlhSNUFHKio0NGMzd0Uxb3RIR3FKdE5LRi1RYUJjT0xOWlFoMjYwSjZZQTYqLWNVZ0FKR0ZpUktsZ1BsKlgqMTYqQioqbSo0QSpDKipyKjRNKkJrKm8qNDIqTVUqcCoxMipOVSprKjFJKk1VLVcqMVkqTlUqbio0SSpCaypsKjFJKk1VKm4qMUkqTVUtVyoxQSpOVSp1SVZwckMqVUY0V0VkQVhSN0gyeEZKM2MqKioqKioqKi0qRSoqKioqKioqKkIqKioqKioqKioqKioqKioqKioqKmNrKio8L2RhdGFWYWx1ZT4KPC9wYXJhbWV0ZXI+Cgo8L296bWw+Cg=="
FINAL_CUT_CONFIG = (
    "YnBsaXN0MDDUAQIDBAUGBwpYJHZlcnNpb25ZJGFyY2hpdmVyVCR0b3BYJG9iamVjdHMSAAGGoF8QD05TS2V5ZWRBcmNoaXZlctEICVRyb290gAGl"
    "CwwVFhdVJG51bGzTDQ4PEBIUV05TLmtleXNaTlMub2JqZWN0c1YkY2xhc3OhEYACoROAA4AEXXBsdWdpblZlcnNpb24QAtIYGRobWiRjbGFzc25h"
    "bWVYJGNsYXNzZXNfEBNOU011dGFibGVEaWN0aW9uYXJ5oxocHVxOU0RpY3Rpb25hcnlYTlNPYmplY3QIERokKTI3SUxRU1lfZm55gIKEhoiKmJqf"
    "qrPJzdoAAAAAAAABAQAAAAAAAAAeAAAAAAAAAAAAAAAAAAAA4w=="
)
CUBE = 'TITLE "t"\nLUT_3D_SIZE 2\n0 0 0\n1 0 0\n0 1 0\n1 1 0\n0 0 1\n1 0 1\n0 1 1\n1 1 1\n'


def test_the_lut_param_is_byte_identical_to_final_cuts():
    assert custom_lut.lut_param_value(FINAL_CUT_REFERENCE) == FINAL_CUT_VALUE


def test_the_effect_config_is_byte_identical_to_final_cuts():
    assert custom_lut.effect_config() == FINAL_CUT_CONFIG


def test_the_reference_reads_back():
    assert custom_lut.lut_reference_from_param(FINAL_CUT_VALUE) == FINAL_CUT_REFERENCE
    value = custom_lut.lut_param_value("0123456789abcdef0123456789abcdef:grade-main")
    assert custom_lut.lut_reference_from_param(value) == "0123456789abcdef0123456789abcdef:grade-main"


# An id Final Cut wrote for a LUT it loaded: the public export above (初眸.CUBE, non-ASCII, upper-case extension).
FINAL_CUT_IDS = {
    "初眸.CUBE": "242c87f74ab51f05bb9f3e715b35bb3f",
}


@pytest.mark.parametrize("file_name,expected", FINAL_CUT_IDS.items())
def test_the_id_is_the_one_final_cut_computes_from_the_file_name(file_name, expected):
    assert custom_lut.fcp_lut_id(file_name) == expected


def test_the_id_follows_the_file_name_exactly():
    assert custom_lut.fcp_lut_id("初眸.cube") != custom_lut.fcp_lut_id("初眸.CUBE")
    with pytest.raises(ValueError, match="file name"):
        custom_lut.fcp_lut_id("/luts/look.cube")


def test_reference_takes_the_id_from_the_file_name_not_its_bytes(tmp_path):
    path = tmp_path / "look.cube"
    path.write_text(CUBE)
    assert custom_lut.lut_reference(str(path)) == f"{custom_lut.fcp_lut_id('look.cube')}:look"
    path.write_text(CUBE.replace("1 1 1", "0.9 0.9 0.9"))
    assert custom_lut.lut_reference(str(path)) == f"{custom_lut.fcp_lut_id('look.cube')}:look"
    assert custom_lut.lut_reference(str(path), "Day 1") == f"{custom_lut.fcp_lut_id('look.cube')}:Day 1"
    if (tmp_path / "LOOK.CUBE").exists():  # case-insensitive volume (macOS default)
        # Final Cut hashes the name it copied, the one on disk, not the casing passed in.
        assert custom_lut.lut_reference(str(tmp_path / "LOOK.CUBE")) == f"{custom_lut.fcp_lut_id('look.cube')}:LOOK"
    assert custom_lut.name_on_disk(str(tmp_path / "missing.cube")) == "missing.cube"
    bad = tmp_path / "notes.cube"
    bad.write_text("hello")
    with pytest.raises(ValueError, match="not a .cube"):
        custom_lut.lut_reference(str(bad))


def test_set_custom_lut_adds_one_effect_resource_and_replaces_not_stacks():
    root = ET.fromstring(XML)
    clip_edits.set_custom_lut(root, [TALK_1, CLONE], "a" * 32 + ":x")
    clip_edits.set_custom_lut(root, [TALK_1], "b" * 32 + ":y")
    effects = [e for e in root.iter("effect") if e.get("uid") == custom_lut.EFFECT_UID]
    assert len(effects) == 1
    luts = clip_edits.resolve(root, TALK_1).findall("filter-video")
    assert len(luts) == 1
    assert custom_lut.lut_reference_from_param(luts[0].find("param[@key='3']").get("value")) == "b" * 32 + ":y"
    assert [p.get("name") for p in luts[0].findall("param")] == ["LUT", "Input", "Output"]


async def test_set_custom_lut_over_mcp(tmp_path, monkeypatch):
    project = tmp_path / "input.fcpxml"
    project.write_text(XML)
    lut = tmp_path / "grade-main.cube"
    lut.write_text(CUBE)
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    out = tmp_path / "lut.fcpxml"
    text = await call("edit", "set_custom_lut", {"filepath": str(project), "clip_paths": [TALK_1, TALK_2],
                                                 "lut_path": str(lut), "output_path": str(out)})
    assert out.exists(), text
    clips = spine(out)
    assert all(c.find("filter-video[@name='Custom LUT']") is not None for c in clips[:2])
    assert clips[2].find("filter-video") is None
    if HAS_DTD:
        assert '"apple_dtd": "passed"' in text


async def test_set_custom_lut_refuses_a_lut_outside_the_sandbox(tmp_path, monkeypatch):
    project = tmp_path / "input.fcpxml"
    project.write_text(XML)
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    text = await call("edit", "set_custom_lut", {"filepath": str(project), "clip_paths": [TALK_1],
                                                 "lut_path": "/etc/hosts"})
    assert "escapes the allowed roots" in text


def test_known_ids_prefer_the_one_final_cut_wrote_over_placeholders():
    root = ET.fromstring(XML)
    clip_edits.set_custom_lut(root, [TALK_1, TALK_2], "a" * 32 + ":look")
    clip_edits.set_custom_lut(root, [CLONE], "c" * 32 + ":look")  # the clip fixed in Final Cut
    assert custom_lut.known_lut_ids(root) == {"look": "c" * 32}


async def test_set_custom_lut_writes_final_cuts_id_over_old_placeholders(tmp_path, monkeypatch):
    import hashlib
    lut = tmp_path / "look.cube"
    lut.write_text(CUBE)
    root = ET.fromstring(XML)
    clip_edits.set_custom_lut(root, [TALK_1, TALK_2], f"{hashlib.md5(CUBE.encode()).hexdigest()}:look")
    project = tmp_path / "input.fcpxml"
    project.write_text(ET.tostring(root, encoding="unicode"))
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    out = tmp_path / "fixed.fcpxml"
    text = await call("edit", "set_custom_lut", {"filepath": str(project), "clip_paths": [TALK_1, TALK_2],
                                                 "lut_path": str(lut), "output_path": str(out)})
    assert '"id_source": "file_name"' in text, text
    ids = {custom_lut.lut_reference_from_param(p.get("value")) for p in ET.parse(out).getroot().iter("param") if p.get("key") == "3"}
    assert ids == {f"{custom_lut.fcp_lut_id('look.cube')}:look"}


async def test_set_custom_lut_takes_an_explicit_id(tmp_path, monkeypatch):
    lut = tmp_path / "look.cube"
    lut.write_text(CUBE)
    project = tmp_path / "input.fcpxml"
    project.write_text(XML)
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path)])
    out = tmp_path / "given.fcpxml"
    text = await call("edit", "set_custom_lut", {"filepath": str(project), "clip_paths": [TALK_1], "lut_path": str(lut),
                                                 "lut_id": "d" * 32, "output_path": str(out)})
    assert '"id_source": "given"' in text, text
