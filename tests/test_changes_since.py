"""``diagnose changes_since`` and ``organize approve``: what changed since a
person said yes. The baseline is the approved version the journal recorded,
by path and sha256; it is never guessed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import server
from fcpxml import journal
from tests.test_changes import basic, clip


@pytest.fixture(autouse=True)
def _own_journal(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("FCP_MCP_JOURNAL", str(tmp_path_factory.mktemp("journal")))


@pytest.fixture
def cut(tmp_path):
    path = tmp_path / "cut.fcpxml"
    path.write_text(basic().xml())
    return path


async def call(group, action, **args):
    return await server.call_tool(group, {"action": action, "args": {k: str(v) if isinstance(v, Path) else v
                                                                     for k, v in args.items()}})


async def text(group, action, **args):
    return (await call(group, action, **args))[0].text


def shorter(path: Path, name: str) -> Path:
    """The cut without its second clip, as Final Cut would export it: the
    journal knows nothing about this file."""
    other = basic()
    other.spine.pop(1)
    out = path.parent / name
    out.write_text(other.xml())
    return out


async def test_approve_records_and_changes_no_file(cut):
    before = {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in cut.parent.iterdir()}
    said = await text("organize", "approve", filepath=cut, note="client said yes")
    assert {p: (p.read_bytes(), p.stat().st_mtime_ns) for p in cut.parent.iterdir()} == before
    (row,) = journal.records(str(cut))
    assert row["action"] == "approve" and row["output"] is None
    assert row["input"] == {"path": str(cut), "sha256": journal.file_hash(str(cut))}
    assert row["args"]["note"] == "client said yes"
    assert journal.file_hash(str(cut)) in said


async def test_changes_since_uses_the_approved_version(cut):
    await text("organize", "approve", filepath=cut)
    after = shorter(cut, "cut_v2.fcpxml")
    reply = await call("diagnose", "changes_since", filepath=after)
    assert '"Two" was removed from the main storyline' in reply[0].text
    assert "Compared with the version you approved" in reply[0].text
    assert reply.structured["schema"] == "fcp-changes/1"
    assert reply.structured["baseline"]["path"] == str(cut)
    raw = await text("diagnose", "changes_since", filepath=after, format="json")
    assert json.loads(raw) == reply.structured


async def test_an_explicit_baseline_wins_and_needs_no_journal(cut, monkeypatch):
    monkeypatch.setenv("FCP_MCP_JOURNAL", "off")
    after = shorter(cut, "cut_v2.fcpxml")
    said = await text("diagnose", "changes_since", filepath=after, baseline=cut)
    assert "1 change: 1 clip removed" in said and "approved" not in said


async def test_no_approval_is_refused_with_both_ways_out(cut):
    said = await text("diagnose", "changes_since", filepath=cut)
    assert said.startswith("Refused:") and '"action": "approve"' in said and "baseline" in said


async def test_a_rendered_preview_is_not_an_approval(cut):
    journal.record({"tool": "preview", "action": "preview_render", "args": {},
                    "input": {"path": str(cut), "sha256": journal.file_hash(str(cut))},
                    "output": {"path": str(cut) + ".mp4", "sha256": "0"}})
    assert (await text("diagnose", "changes_since", filepath=cut)).startswith("Refused:")


async def test_an_approved_file_that_was_saved_over_is_refused(cut):
    await text("organize", "approve", filepath=cut)
    sha = journal.file_hash(str(cut))
    cut.write_text(cut.read_text().replace("Three", "3"))
    said = await text("diagnose", "changes_since", filepath=cut)
    assert said.startswith("Refused:") and sha in said and journal.file_hash(str(cut)) in said


async def test_an_approved_file_that_is_gone_is_refused(cut):
    await text("organize", "approve", filepath=cut)
    after = shorter(cut, "cut_v2.fcpxml")
    cut.unlink()
    said = await text("diagnose", "changes_since", filepath=after)
    assert said.startswith("Refused:") and "no longer there" in said


async def test_the_approval_of_this_cuts_own_past_beats_a_later_one_beside_it(cut):
    """Two cuts in one folder: the folder is the project, but an approval of
    the version this file was made from is the one that counts."""
    await text("organize", "approve", filepath=cut)
    await text("edit", "delete_clips", filepath=cut, clip_ids=["Two"], output_path=cut.parent / "cut_v2.fcpxml")
    teaser = shorter(cut, "teaser.fcpxml")
    teaser.write_text(teaser.read_text().replace("Three", "Tease"))
    await text("organize", "approve", filepath=teaser)
    reply = await call("diagnose", "changes_since", filepath=cut.parent / "cut_v2.fcpxml")
    assert reply.structured["baseline"]["path"] == str(cut)
    # a file with no recorded past takes the latest approval in the folder
    loose = shorter(cut, "from_final_cut.fcpxml")
    reply = await call("diagnose", "changes_since", filepath=loose)
    assert reply.structured["baseline"]["path"] == str(teaser)


async def test_the_last_approval_of_a_line_wins(cut):
    await text("organize", "approve", filepath=cut)
    v2 = cut.parent / "cut_v2.fcpxml"
    await text("edit", "delete_clips", filepath=cut, clip_ids=["Two"], output_path=v2)
    await text("organize", "approve", filepath=v2)
    reply = await call("diagnose", "changes_since", filepath=v2)
    assert reply.structured["identical"] is True


async def test_approve_refuses_when_the_journal_is_off(cut, monkeypatch):
    monkeypatch.setenv("FCP_MCP_JOURNAL", "off")
    assert (await text("organize", "approve", filepath=cut)).startswith("Refused:")
    assert "FCP_MCP_JOURNAL" in await text("diagnose", "changes_since", filepath=cut)


async def test_undo_steps_over_an_approval(cut):
    """An approval writes no file, so there is nothing of it to undo: the
    edit before it is the last operation."""
    v2 = cut.parent / "cut_v2.fcpxml"
    await text("edit", "delete_clips", filepath=cut, clip_ids=["Two"], output_path=v2)
    await text("organize", "approve", filepath=v2)
    assert "Undid 1 operation" in await text("organize", "undo", filepath=cut)
    assert not v2.exists()
    assert "| organize | approve | cut_v2.fcpxml |" in await text("organize", "history", filepath=cut)


async def test_an_approval_does_not_open_the_review_gate(cut):
    await text("organize", "approve", filepath=cut)
    assert (await text("deliver", "export_csv", filepath=cut)).startswith("Refused:")


async def test_expected_sha256_guards_both(cut):
    for group, action in (("organize", "approve"), ("diagnose", "changes_since")):
        assert "changed since you last read it" in await text(group, action, filepath=cut, expected_sha256="0" * 64)
    assert journal.records(str(cut)) == []


async def test_a_bad_baseline_or_format_is_refused(cut, tmp_path):
    assert "File not found" in await text("diagnose", "changes_since", filepath=cut, baseline=tmp_path / "no.fcpxml")
    assert "format must be" in await text("diagnose", "changes_since", filepath=cut, baseline=cut, format="xml")


async def test_the_older_diff_is_untouched(cut):
    after = shorter(cut, "cut_v2.fcpxml")
    said = await text("diagnose", "diff_timelines", filepath_a=cut, filepath_b=after)
    assert "| REMOVED | Two |" in said
    assert clip("x", "x", 0, 1)["kind"] == "clip"
