"""``organize receipt``: one honest page per run, made from the journal.

Every claim on the page is checked against what was really done here: the
files on disk, the ledger rows, and what ``undo`` then really does.
"""

from __future__ import annotations

import html
import json
import os
import random
import re
import shutil
import time
from html.parser import HTMLParser
from pathlib import Path

import pytest

import server
from fcpxml import journal, palette, receipt
from tests.test_changes import basic
from tests.test_palette import off_palette


@pytest.fixture(autouse=True)
def _own_journal(tmp_path_factory, monkeypatch):
    monkeypatch.setenv("FCP_MCP_JOURNAL", str(tmp_path_factory.mktemp("journal")))


@pytest.fixture
def cut(tmp_path):
    path = tmp_path / "cut.fcpxml"
    path.write_text(basic().xml())
    return path


async def text(group, action, **args):
    reply = await server.call_tool(group, {"action": action, "args": {
        k: str(v) if isinstance(v, Path) else v for k, v in args.items()}})
    return reply[0].text


async def delete(src: Path, name: str, clip="Two") -> Path:
    out = src.parent / name
    said = await text("edit", "delete_clips", filepath=src, clip_ids=[clip], output_path=out)
    assert out.is_file(), said
    return out


def section(page: str, title: str) -> str:
    return page.split(f"## {title}\n", 1)[1].split("\n## ", 1)[0]


async def test_a_run_reads_asked_done_changed_checked_undo(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    await delete(v2, "cut_v3.fcpxml", "Four")
    page = await text("organize", "receipt", filepath=cut, request="Lose Two and the ending, please.")
    assert re.findall(r"^## (.*)$", page, re.M) == ["Asked", "Done", "Changed", "Checks", "Undo", "Not on this page"]
    assert "> Lose Two and the ending, please." in section(page, "Asked")
    assert section(page, "Done").count("as written") == 2
    changed = section(page, "Changed")
    assert "`cut.fcpxml` to `cut_v3.fcpxml`" in changed
    assert '"Two" was removed from the main storyline' in changed and '"Four" was removed' in changed
    assert "2 changes: 2 clips removed" in changed
    assert "Failed and refused calls are not here" in section(page, "Not on this page")


async def test_without_a_request_it_says_so_and_lists_the_operations(cut):
    await delete(cut, "cut_v2.fcpxml")
    asked = section(await text("organize", "receipt", filepath=cut), "Asked")
    assert "Request not recorded" in asked and "edit delete_clips" in asked


async def test_the_undo_shown_for_each_step_is_what_undo_does(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    v3 = await delete(v2, "cut_v3.fcpxml", "Four")
    undo = section(await text("organize", "receipt", filepath=cut), "Undo")
    calls = [json.loads(c) for c in re.findall(r"`organize (\{.*?\}\})`", undo)]
    assert [c["args"]["n"] for c in calls] == [2, 1]
    await server.call_tool("organize", calls[1])
    assert v2.exists() and not v3.exists()
    assert {c["args"]["filepath"] for c in calls} == {str(cut)}
    page = await text("organize", "receipt", filepath=v2)
    assert f'"filepath": "{cut}"' in page  # never a file the undo itself moves
    assert "undone by step 3 |" in section(page, "Done") and "moved to" in section(page, "Done")
    assert [json.loads(c)["args"]["n"] for c in re.findall(r"`organize (\{.*?\}\})`", section(page, "Undo"))] == [1]
    # what the run left standing is what is compared
    assert "`cut.fcpxml` to `cut_v2.fcpxml`" in section(page, "Changed")


async def test_a_step_undo_cannot_reach_is_not_given_an_undo_call(cut):
    """``undo`` goes by path: a name it set aside once is not undone again."""
    await delete(cut, "cut_v2.fcpxml")
    await text("organize", "undo", filepath=cut)
    v2 = await delete(cut, "cut_v2.fcpxml")
    undo = section(await text("organize", "receipt", filepath=cut), "Undo")
    assert "Undo does not reach it" in undo and '"n"' not in undo
    assert "Nothing to undo" in await text("organize", "undo", filepath=cut) and v2.exists()


async def test_missing_and_changed_outputs_are_shown_as_such(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    v3 = await delete(cut, "cut_v3.fcpxml", "Four")
    v2.unlink()
    v3.write_text(v3.read_text().replace("Three", "3"))
    page = await text("organize", "receipt", filepath=cut)
    done = section(page, "Done")
    assert "missing" in done and "changed after this step, outside the journal" in done and "as written" not in done
    changed = section(page, "Changed")
    assert "cut_v2.fcpxml` is missing" in changed and "changed after this run wrote it" in changed
    assert "was removed" not in changed
    undo = section(page, "Undo")
    assert "undo will refuse" in undo and "nothing to move" in undo and '"n"' not in undo


async def test_an_input_saved_over_since_cannot_be_compared(cut):
    await delete(cut, "cut_v2.fcpxml")
    cut.write_text(cut.read_text().replace("Three", "3"))
    changed = section(await text("organize", "receipt", filepath=cut), "Changed")
    assert "`cut.fcpxml` is not as it was when the run began" in changed and "was removed" not in changed


async def test_an_output_written_over_by_a_later_step_names_the_step(cut):
    await delete(cut, "cut_v2.fcpxml")
    await delete(cut, "cut_v2.fcpxml", "Four")
    done = section(await text("organize", "receipt", filepath=cut), "Done")
    assert "written over by step 2" in done and done.count("as written") == 1


async def test_two_lines_of_work_are_compared_each_on_its_own(cut):
    await delete(cut, "a.fcpxml")
    await delete(cut, "b.fcpxml", "Four")
    changed = section(await text("organize", "receipt", filepath=cut), "Changed")
    assert "`cut.fcpxml` to `b.fcpxml`" in changed and "`cut.fcpxml` to `a.fcpxml`" in changed


async def test_everything_undone_is_said(cut):
    await delete(cut, "cut_v2.fcpxml")
    await text("organize", "undo", filepath=cut)
    changed = section(await text("organize", "receipt", filepath=cut), "Changed")
    assert "Every version this run wrote was undone" in changed


# -- every undo call, carried out ----------------------------------------------

def snapshot(folder: Path) -> dict:
    return {p.relative_to(folder): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def restore(folder: Path, was: dict):
    shutil.rmtree(folder)
    folder.mkdir()
    for name, data in was.items():
        (folder / name).parent.mkdir(parents=True, exist_ok=True)
        (folder / name).write_bytes(data)


async def carry_out(cut: Path) -> int:
    """Make the printed undo calls for real, each from the same state, and
    hold what is gone against what the page said would go."""
    page = await text("organize", "receipt", filepath=cut)
    ledger = Path(os.environ["FCP_MCP_JOURNAL"])
    was, books = snapshot(cut.parent), snapshot(ledger)
    outputs = {int(r[0]): r[1] for r in re.findall(r"^\| (\d+) \|(?:[^|]*\|){3} `([^`]*)` \|", section(page, "Done"), re.M)}
    lines = re.findall(r"^- Step (\d+), (.*)$", section(page, "Undo"), re.M)
    made = 0
    for step, said in lines:
        call = re.search(r"`organize (\{.*\}\})`", said)
        if not call:
            continue
        also = re.search(r"Also takes back steps? ([\d, and]+)\.", said)
        steps = [int(step)] + ([int(n) for n in re.findall(r"\d+", also.group(1))] if also else [])
        args = json.loads(call.group(1))
        assert Path(args["args"]["filepath"]).exists()
        reply = (await server.call_tool("organize", args))[0].text
        gone = sorted(str(p) for p in set(was) - set(snapshot(cut.parent)))
        assert gone == sorted(outputs[n] for n in steps), f"{said}\n{reply}"
        assert f"Undid {len(steps)} operation" in reply
        restore(cut.parent, was)
        restore(ledger, books)
        made += 1
    return made


async def test_the_same_file_written_twice_belongs_to_the_later_step(cut):
    """The same name, the same bytes: a count of 2 would move one file."""
    await delete(cut, "cut_v2.fcpxml")
    await delete(cut, "cut_v2.fcpxml")
    page = await text("organize", "receipt", filepath=cut)
    assert section(page, "Done").count("written over by step 2") == 1
    assert re.findall(r'"n": (\d+)', page) == ["1"] and await carry_out(cut) == 1


async def test_content_that_comes_back_is_still_the_later_steps(cut):
    await delete(cut, "cut_v2.fcpxml")
    await delete(cut, "cut_v2.fcpxml", "Four")
    await delete(cut, "cut_v2.fcpxml")
    done = section(await text("organize", "receipt", filepath=cut), "Done")
    assert (done.count("written over by step 2"), done.count("written over by step 3"), done.count("as written")) == (1, 1, 1)
    assert await carry_out(cut) == 1


async def test_a_missing_later_file_is_not_said_to_be_taken_back(cut):
    await delete(cut, "a.fcpxml")
    b = await delete(cut, "b.fcpxml", "Four")
    await delete(cut, "c.fcpxml", "One")
    b.unlink()
    undo = section(await text("organize", "receipt", filepath=cut), "Undo")
    assert "Also takes back step 3." in undo and await carry_out(cut) == 2


async def test_an_overwritten_file_does_not_block_the_steps_before_it(cut):
    await delete(cut, "a.fcpxml")
    await delete(cut, "b.fcpxml", "Four")
    await delete(cut, "b.fcpxml", "One")
    assert await carry_out(cut) == 2


async def test_rows_that_read_the_same_are_still_two_rows(cut):
    await delete(cut, "a.fcpxml")
    await delete(cut, "b.fcpxml", "Four")
    ledger = journal._ledger_file(str(cut))
    first, second = ledger.read_text().splitlines()
    ledger.write_text("\n".join((first, first, second)) + "\n")
    page = await text("organize", "receipt", filepath=cut)
    assert steps(page) == 3 and await carry_out(cut) == 2


async def test_a_row_appended_while_the_page_is_made_does_not_break_it(cut, monkeypatch):
    await delete(cut, "a.fcpxml")
    real, reads = journal.records, []

    def records(path, limit=None):
        rows = real(path, limit)
        reads.append(1)
        journal.record({**rows[-1], "action": f"late {len(reads)}"})
        return rows
    monkeypatch.setattr(journal, "records", records)
    facts = receipt.build(str(cut), check=lambda p: {"verdict": "", "issues": []})
    assert [s["what"] for s in facts["steps"]] == ["edit delete_clips"]


async def test_an_undo_call_names_a_file_it_does_not_move(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    v3 = await delete(v2, "cut_v3.fcpxml", "Four")
    cut.unlink()  # every file left is one that some undo moves
    calls = [json.loads(c)["args"] for c in re.findall(r"`organize (\{.*?\}\})`", await text("organize", "receipt", filepath=v3))]
    assert calls[1] == {"filepath": str(v2), "n": 1} and calls[0]["n"] == 2
    assert await carry_out(v3) == 2


async def test_more_steps_back_than_one_undo_takes(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    row = journal.records(str(cut))[0]
    for n in range(50):
        path = cut.parent / f"n{n}.fcpxml"
        path.write_bytes(v2.read_bytes())
        journal.record({**row, "ts": time.time(), "output": {"path": str(path), "sha256": journal.file_hash(str(path))}})
    page = await text("organize", "receipt", filepath=cut)
    assert "More than 50 operations back" in page and '"n": 51' not in page and '"n": 50' in page


@pytest.mark.parametrize("seed", range(12))
async def test_every_printed_undo_does_what_the_page_says(cut, seed):
    """Random runs over a few names, with files written over, undone, lost and
    edited by hand in between."""
    rng = random.Random(seed)
    for _ in range(7):
        there = [cut] + [p for p in sorted(cut.parent.glob("v*.fcpxml"))]
        act = rng.random()
        if act < 0.65:
            await delete(cut, f"v{rng.randint(1, 4)}.fcpxml", rng.choice(["One", "Two", "Four"]))
        elif act < 0.8:
            await text("organize", "undo", filepath=cut)
        elif len(there) > 1:
            lost = rng.choice(there[1:])
            lost.unlink() if act < 0.9 else lost.write_text(lost.read_text() + "<!-- by hand -->")
    if journal.records(str(cut)):
        await carry_out(cut)


# -- what a run is -------------------------------------------------------------

def back_date(cut: Path, minutes: list[float]):
    """Rewrite the ledger so that each row is that many minutes old."""
    ledger = journal._ledger_file(str(cut))
    rows = [json.loads(line) for line in ledger.read_text().splitlines()]
    assert len(rows) == len(minutes)
    now = time.time()
    ledger.write_text("".join(json.dumps({**r, "ts": now - 60 * m}, sort_keys=True) + "\n" for r, m in zip(rows, minutes)))


async def three(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    v3 = await delete(v2, "cut_v3.fcpxml", "Four")
    await delete(v3, "cut_v4.fcpxml", "One")


def steps(page):
    return len(re.findall(r"^\| \d+ \|", section(page, "Done"), re.M))


async def test_a_run_ends_at_a_pause_and_the_page_states_the_rule(cut):
    await three(cut)
    back_date(cut, [90, 45, 20])
    page = await text("organize", "receipt", filepath=cut)
    assert steps(page) == 2 and "more than 30 minutes" in page and "1 earlier operation" in page
    assert "`cut_v2.fcpxml` to `cut_v4.fcpxml`" in section(page, "Changed")
    page = await text("organize", "receipt", filepath=cut, gap_minutes=60)
    assert steps(page) == 3 and "more than 60 minutes" in page
    assert steps(await text("organize", "receipt", filepath=cut, gap_minutes=10)) == 1


async def test_since_takes_everything_from_a_time(cut):
    await three(cut)
    back_date(cut, [300, 90, 20])
    assert steps(await text("organize", "receipt", filepath=cut, since="2h")) == 2
    stamp = time.strftime("%Y-%m-%dT%H:%M", time.localtime(time.time() - 60 * 400))
    page = await text("organize", "receipt", filepath=cut, since=stamp)
    assert steps(page) == 3 and "since" in page
    assert "nothing" in (await text("organize", "receipt", filepath=cut, since="5m")).lower()
    for bad in ("yesterday", "0h", "-3m", ""):
        said = await text("organize", "receipt", filepath=cut, since=bad)
        assert "since must be" in said, bad
    assert "gap_minutes must be" in await text("organize", "receipt", filepath=cut, gap_minutes=0)


# -- checks --------------------------------------------------------------------

async def test_checks_say_which_version_and_when(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    journal.record({"tool": "preview", "action": "preview_render", "args": {"filepath": str(cut)},
                    "input": {"path": str(cut), "sha256": journal.file_hash(str(cut))},
                    "output": {"path": str(cut.parent / "p.mp4"), "sha256": "0"}})
    checks = section(await text("organize", "receipt", filepath=cut), "Checks")
    assert "Run just now, for this page, on `cut_v2.fcpxml`" in checks
    assert "`cut.fcpxml`, not the final version" in checks
    assert "No rendered preview of `cut_v2.fcpxml`" in checks and "Not approved" in checks
    await text("organize", "approve", filepath=v2)
    checks = section(await text("organize", "receipt", filepath=cut), "Checks")
    assert "Approved" in checks and "Not approved" not in checks


async def test_the_checks_are_the_ones_validate_timeline_runs(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    tl = server._require_timeline(str(v2))[1]
    _, issues, _ = server._diagnose(tl)
    checks = section(await text("organize", "receipt", filepath=cut), "Checks")
    assert f"{server._verdict(issues)}: {server._tally_text(issues)}" in checks


# -- the file ------------------------------------------------------------------

class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags, self.attrs, self.words = [], [], []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs += attrs

    def handle_data(self, data):
        self.words.append(data)


async def test_write_makes_one_self_contained_file_and_never_overwrites(cut):
    await delete(cut, "cut_v2.fcpxml")
    said = await text("organize", "receipt", filepath=cut, write=True, request="Go")
    first = cut.parent / "cut_receipt.html"
    assert str(first) in said and first.is_file()
    was = first.read_bytes()
    said = await text("organize", "receipt", filepath=cut, write=True)
    assert str(cut.parent / "cut_receipt_2.html") in said and first.read_bytes() == was
    said = await text("organize", "receipt", filepath=cut, write=True, output_path=first)
    assert "already there" in said and first.read_bytes() == was
    assert "must end in .html" in await text(
        "organize", "receipt", filepath=cut, write=True, output_path=cut.parent / "r.fcpxml")
    assert "escapes" in await text("organize", "receipt", filepath=cut, write=True, output_path="/tmp/r.html")

    page = Page()
    page.feed(was.decode())
    assert not {"script", "link", "img", "iframe", "object", "form"} & set(page.tags)
    assert not [a for a in page.attrs if a[0] in ("src", "href", "action") or a[0].startswith("on")]
    assert "url(" not in was.decode() and "@import" not in was.decode()
    assert off_palette(was.decode()) == []
    assert "width=device-width" in was.decode() and "default-src 'none'" in html.unescape(was.decode())


async def test_the_written_page_is_not_an_operation_undo_would_count(cut):
    v2 = await delete(cut, "cut_v2.fcpxml")
    await text("organize", "receipt", filepath=cut, write=True)
    assert len(journal.records(str(cut))) == 1
    assert "cut_v2.fcpxml" in await text("organize", "undo", filepath=cut) and not v2.exists()


async def test_the_reply_writes_nothing_unless_asked(cut):
    await delete(cut, "cut_v2.fcpxml")
    before = sorted(os.listdir(cut.parent))
    await text("organize", "receipt", filepath=cut)
    assert sorted(os.listdir(cut.parent)) == before


EVIL = '<img src=x onerror=alert(1)>&"\'`|*_[a](b)'


async def test_names_paths_and_the_request_are_escaped(tmp_path):
    folder = tmp_path / "<b>bold & co"
    folder.mkdir()
    cut = basic()
    cut.spine[1]["name"] = EVIL
    src = folder / "a<i>`x`|y.fcpxml"
    src.write_text(cut.xml())
    out = folder / "b<script>.fcpxml"
    await text("edit", "delete_clips", filepath=src, clip_ids=[EVIL], output_path=out)
    assert out.is_file()
    ask = "Cut <script>alert(1)</script>\n# not a heading | and `code`"
    reply = await text("organize", "receipt", filepath=src, request=ask, write=True)
    (written,) = folder.glob("*_receipt.html")
    raw = written.read_text()
    page = Page()
    page.feed(raw)
    assert not {"script", "img", "b", "i"} & set(page.tags)
    words = "".join(page.words)
    assert EVIL in words and ask in words and "b<script>.fcpxml" in words
    assert f"``{written}``" in reply  # the path itself, copyable
    outside_code = re.sub(r"(?<![`\\])(`+)(?!`).*?(?<!`)\1(?!`)", "", reply)
    assert not re.search(r"(?<!\\)<(script|img|b|i)\b", outside_code)
    assert "\n# not a heading" not in reply
    rows = [line for line in section(reply, "Done").splitlines() if line.startswith("|")]
    assert len({len(re.findall(r"(?<!\\)\|", r)) for r in rows}) == 1


async def test_an_empty_or_disabled_journal_is_said(cut, monkeypatch):
    assert "No operations are recorded" in await text("organize", "receipt", filepath=cut)
    monkeypatch.setenv("FCP_MCP_JOURNAL", "off")
    assert "journal is off" in await text("organize", "receipt", filepath=cut)


TEXT_BOXES = """() => {
  const width = document.documentElement.clientWidth, boxes = [], out = [], hit = [];
  const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  for (let n; n = walk.nextNode();) {
    if (!n.data.trim()) continue;
    const range = document.createRange(); range.selectNodeContents(n);
    for (const b of range.getClientRects()) {
      boxes.push(b);
      if (b.left < 0 || b.right > width + 0.5) out.push(n.data.slice(0, 40));
    }
  }
  boxes.forEach((a, i) => boxes.slice(i + 1).forEach(b => {
    if (Math.min(a.right, b.right) - Math.max(a.left, b.left) > 1 &&
        Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top) > 4) hit.push([a.top, b.top]);
  }));
  return {sideways: document.documentElement.scrollWidth - width, boxes: boxes.length, out, hit};
}"""


@pytest.mark.parametrize("width", [390, 1200])
async def test_the_page_fits_a_phone_and_a_desk(tmp_path, width):
    api = pytest.importorskip("playwright.async_api")
    cut = tmp_path / ("a_very_long_project_name_without_a_single_space_" * 3 + ".fcpxml")
    cut.write_text(basic().xml().replace('"Two"', f'"{"Unbroken" * 20}"'))
    out = cut.parent / "cut_v2.fcpxml"
    await text("edit", "delete_clips", filepath=cut, clip_ids=["Unbroken" * 20], output_path=out)
    assert out.is_file()
    await text("organize", "receipt", filepath=out, write=True, request="word " * 60 + "x" * 300)
    async with api.async_playwright() as p:
        try:
            browser = await p.chromium.launch()
        except api.Error as exc:
            pytest.skip(f"no Chromium here: {str(exc).splitlines()[0]}")
        page = await browser.new_page(viewport={"width": width, "height": 900})
        asked = []
        page.on("request", lambda r: asked.append(r.url))
        await page.goto((cut.parent / "cut_v2_receipt.html").as_uri())
        seen = await page.evaluate(TEXT_BOXES)
        await browser.close()
    assert seen["boxes"] > 40 and len(asked) == 1
    assert (seen["sideways"], seen["out"], seen["hit"]) == (0, [], [])


def test_the_page_reads_its_colours_from_the_palette():
    assert palette.dark("ground") in receipt.STYLE and off_palette(receipt.STYLE) == []
