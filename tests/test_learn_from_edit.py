"""learn_from_edit: what an editor changed, and settings that hold up on cuts it never saw.

The talks and the editor are synthetic (tests/edit_sim.py). Structure tests
hand the quiet ranges in, so they run without ffmpeg.
"""

import asyncio
import json
import os
import random
import shutil
import stat
from fractions import Fraction
from pathlib import Path

import pytest

import server
from fcpxml import edit_compare as ec
from fcpxml import edit_fit as ef
from fcpxml import edit_profiles as ep
from fcpxml.media_intel import detect_silence
from fcpxml.safe_xml import safe_fromstring, safe_parse
from tests import edit_sim as sim
from tools import learn as learn_tools

needs_ffmpeg = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
F = Fraction
FRAME = sim.FRAME
NOW = ef.Settings(F(-30), F(1, 2), F(1, 20))


def call(group, action, **args):
    return asyncio.run(server.call_tool(group, {"action": action, "args": args}))


def learn(rough, finished, **more):
    reply = call("organize", "learn_from_edit", rough=rough, finished=finished, **more)
    assert hasattr(reply, "structured"), reply[0].text
    return reply[0].text, reply.structured


# -- structure, no media ---------------------------------------------------------

TALK = sim.Talk(Path("/nowhere/talk.wav"), F(60), [], -50, -10)
CODED = sim.Talk(Path("/nowhere/talk.wav"), F(60), [], -50, -10, origin=3600)
OTHER = sim.Talk(Path("/nowhere/broll.mov"), F(60), [], -50, -10)
# Speech 0-10, 12-20, 23-40, 41-60; quiet between.
QUIET = [(F(10), F(12)), (F(20), F(23)), (F(40), F(41))]


def r(*pairs):
    return [(F(a), F(b)) for a, b in pairs]


def cut_of(ranges, talk=TALK, body=None, extra=""):
    xml = sim.document(body if body is not None else sim.clips(talk, ranges), [talk, OTHER], extra=extra)
    cut = ec.read_cut(safe_fromstring(xml))
    says_nothing_of_itself(cut)
    return cut


def says_nothing_of_itself(cut, quiet=QUIET):
    """A cut compared with itself has no edits. Every cut these tests build goes through here."""
    assert ec.find_moves(cut, cut) == []
    for path in cut.files:
        for q in (quiet, [], None):
            c = ec.compare_file(cut, cut, path, q)
            assert (c.removed, c.restored, c.connected_removed, c.connected_added, c.edits) == (0, 0, 0, 0, 0)
            assert (c.taken_out, c.brought_in, c.lifted) == ([], [], [])


def compared(rough, finished, quiet=QUIET, path=str(TALK.path)):
    return ec.compare_file(rough, finished, path, quiet)


def test_blading_and_moving_clips_is_not_a_change_of_source():
    rough = cut_of(r((0, 60)))
    finished = cut_of(r((30, 45), (0, 15), (15, 30), (45, 60)))
    c = compared(rough, finished)
    assert (c.removed, c.restored, c.edits, c.trims, c.taken_out) == (0, 0, 0, [], [])
    (move,) = ec.find_moves(rough, finished)
    assert (move.parts, move.earlier) == (((str(TALK.path), 30, 45),), True)


def test_a_bladed_clip_in_order_is_no_move():
    assert ec.find_moves(cut_of(r((0, 60))), cut_of(r((0, 7), (7, 30), (30, 60)))) == []
    # Nor is closing up after something in between went.
    assert ec.find_moves(cut_of(r((0, 20), (20, 40), (40, 60))), cut_of(r((0, 20), (40, 60)))) == []


@pytest.mark.parametrize("talk", [TALK, CODED])
def test_padding_is_what_is_left_on_each_side(talk):
    rough = cut_of(r((0, 60)), talk)
    finished = cut_of(r((0, "10.2"), ("11.7", "20.1"), ("22.5", 60)), talk)
    c = compared(rough, finished)
    assert [(p.start, p.change, p.after, p.before) for p in c.pauses] == [
        (10, "cut", F(1, 5), F(3, 10)), (20, "cut", F(1, 10), F(1, 2)), (40, "", None, None)]
    assert c.removed == F("1.5") + F("2.4") and c.edits == 2 and c.taken_out == []


def test_a_cut_into_the_speech_is_negative_padding():
    c = compared(cut_of(r((0, 60))), cut_of(r((0, "9.9"), (12, 60))))
    assert (c.pauses[0].after, c.pauses[0].before) == (F(-1, 10), 0)


def test_source_is_named_on_the_files_own_timecode():
    c = compared(cut_of(r((0, 60)), CODED), cut_of(r((0, 24), (30, 60)), CODED))
    assert c.taken_out == [(24, 30)]
    assert c.file.label(F(24)) == "01:00:24:00" and c.file.clock(F(24)) == 3624


def test_pauses_put_back_and_sentences_taken_out_and_restored():
    # The rough cut dropped all three pauses and the tail; the editor reopened
    # two pauses, took out 23-40 and brought the tail back.
    rough = cut_of(r((0, 10), (12, 20), (23, 40), (41, 50)))
    finished = cut_of(r((0, 11), (11, 20), (41, 60)))
    c = compared(rough, finished)
    assert c.stretches == [(0, 50)]
    assert [(p.start, p.change) for p in c.pauses] == [(10, "put back")]
    # The pauses beside the sentence went with it: they say nothing about pauses.
    assert c.taken_out == [(20, 41)] and c.brought_in == [(50, 60)]
    assert (c.removed, c.restored) == (17, 2 + 10)


def test_a_clip_lifted_off_the_storyline_is_not_removed():
    body = sim.clips(TALK, r((0, 30))).replace(
        '"/>', '"><asset-clip ref="a1" lane="1" name="t" offset="5s" start="30s" duration="30s"/></asset-clip>')
    c = compared(cut_of(r((0, 60))), cut_of(None, body=body))
    assert (c.removed, c.taken_out, c.lifted) == (0, [], [(30, 60)])


def test_a_clip_wrapped_in_a_clip_element_reads_the_same():
    body = ('<clip name="t" offset="0s" start="10s" duration="20s"><video ref="a1" offset="4s" start="3604s"/>'
            '</clip>')
    piece, = cut_of(None, CODED, body=body).main
    assert (piece.start, piece.end) == (10, 30)


def test_a_switched_off_clip_is_not_in_the_cut_and_is_said():
    body = sim.clips(TALK, r((0, 30))) + sim.clips(TALK, r((30, 60))).replace("<asset-clip", '<asset-clip enabled="0"')
    cut = cut_of(None, body=body)
    assert len(cut.main) == 1 and cut.switched_off == ["talk"]


INNER = '<asset-clip ref="a1" name="t" offset="0s" start="20s" duration="20s"/>'
COMPOUND = f'<media id="m1" name="Comp"><sequence format="r1"><spine>{INNER}</spine></sequence></media>'
MULTI = f'<media id="m1" name="Multi"><multicam format="r1"><mc-angle angleID="x">{INNER}</mc-angle></multicam></media>'


@pytest.mark.parametrize("middle, extra, reason", [
    ('<asset-clip ref="a1" name="Fast" offset="20s" start="10s" duration="10s"><timeMap><timept time="0s" value="0s"/>'
     '<timept time="30s" value="60s"/></timeMap></asset-clip>', "", "speed changed"),
    ('<asset-clip ref="a1" name="Conf" offset="20s" start="20s" duration="20s"><conform-rate srcFrameRate="25"/>'
     '</asset-clip>', "", "frame rate converted"),
    ('<ref-clip ref="m1" name="Comp" offset="20s" duration="20s"/>', COMPOUND, "compound clip"),
    ('<mc-clip ref="m1" name="Multi" offset="20s" duration="20s"/>', MULTI, "multicam clip"),
    (f'<sync-clip name="Sync" offset="20s" duration="20s">{INNER}</sync-clip>', "", "synchronized clip"),
    (f'<audition offset="20s" duration="20s">{INNER}</audition>', "", "audition"),
])
def test_what_cannot_be_read_is_named_and_never_called_removed(middle, extra, reason):
    """The middle third is still in the cut, inside something unreadable."""
    body = sim.clips(TALK, r((0, 20))) + middle + sim.clips(TALK, r((40, 60)))
    finished = cut_of(None, body=body, extra=extra)
    (unread,) = finished.unread
    assert unread.reason.startswith(reason) and unread.name
    c = compared(cut_of(r((0, 60))), finished)
    assert c.removed == 0 and c.taken_out == [] and c.trims == []
    assert ec.total(ec.intersect(c.unknown, r((20, 40)))) == 20


@pytest.mark.parametrize("talk", [TALK, CODED])
def test_a_retimed_clip_hides_only_the_source_its_map_plays(talk):
    middle = (f'<asset-clip ref="a1" name="Fast" offset="20s" start="{talk.origin + 20}s" duration="10s"><timeMap>'
              f'<timept time="{talk.origin + 20}s" value="{talk.origin + 20}s"/>'
              f'<timept time="{talk.origin + 30}s" value="{talk.origin + 40}s"/></timeMap></asset-clip>')
    finished = cut_of(None, talk, body=sim.clips(talk, r((0, 20))) + middle + sim.clips(talk, r((40, 50))))
    c = compared(cut_of(r((0, 60)), talk), finished)
    assert c.unknown == [(20, 40)] and c.removed == 10 and c.taken_out == [(50, 60)]


@pytest.mark.parametrize("start", [5, 20])
def test_a_speed_map_that_misses_the_clip_leaves_the_whole_file_out(tmp_path, start):
    """change_speed counts its map from the clip's head; which source that is on Final Cut's clock is a guess."""
    path, out = tmp_path / "a.fcpxml", tmp_path / "fast.fcpxml"
    path.write_text(sim.document(sim.clips(TALK, r((start, 40))), [TALK]))
    call("edit", "change_speed", filepath=str(path), clip_id="talk", speed=2, output_path=str(out))
    out.write_text(out.read_text().replace('scaleEnabled="1"', 'scaleEnabled="0"'))
    text, data = learn(str(path), str(out))
    assert data["cuts"][0]["could_not_read"]["rows"][0]["files_left_out_whole"] == ["talk.wav"]
    assert data["cuts"][0]["removed"] == "0s"
    assert "speed changed, so all of talk.wav is left out" in text and "could not be read are not counted" in text


def test_what_hangs_off_an_unread_clip_is_still_compared():
    body = ('<ref-clip ref="m1" name="Comp" offset="0s" duration="20s">'
            '<asset-clip ref="a2" lane="1" name="b" offset="1s" start="5s" duration="4s"/></ref-clip>')
    cut = cut_of(None, body=body, extra=COMPOUND)
    assert [(p.start, p.end) for p in cut.connected] == [(5, 9)]
    assert str(OTHER.path) not in cut.unread[0].cover


MAP = '<timeMap><timept time="0s" value="0s" interp="linear"/><timept time="10s" value="20s" interp="linear"/></timeMap>'


@pytest.mark.parametrize("retime", [MAP, '<conform-rate srcFrameRate="24"/>'])
@pytest.mark.parametrize("shape", [
    '<clip name="fast" offset="20s" start="0s" duration="10s">{}<video ref="a1" offset="0s" start="0s" duration="10s"/></clip>',
    '<ref-clip ref="m1" name="fast" offset="20s" duration="10s">{}</ref-clip>',
    # the speed change sits on the sound half only
    '<clip name="fast" offset="20s" start="0s" duration="10s"><video ref="a1" offset="0s" start="0s" duration="10s">'
    '<audio lane="-1" ref="a1" offset="0s" start="0s" duration="10s">{}</audio></video></clip>'])
def test_a_speed_change_on_a_wrapper_reaches_what_it_wraps(shape, retime):
    """10 s on the storyline play 20 s of the file, and the inner element says 10."""
    inner = sim.clips(TALK, r((0, 10)))
    extra = f'<media id="m1" name="m"><sequence format="r1"><spine>{inner}</spine></sequence></media>'
    body = sim.clips(TALK, r((40, 60))) + shape.format(retime)
    finished = cut_of(None, body=body, extra=extra)
    assert [u.name for u in finished.unread] == ["fast"]
    c = compared(cut_of(r((0, 60))), finished, None)
    assert c.unknown[0][0] == 0 and c.unknown[0][1] >= 20 and not ec.within(c.taken_out, (F(0), F(20)))


def wrapped(inside, video="", start=0, tail="</video>"):
    return (f'<clip name="t" offset="0s" start="{start}s" duration="20s"><video ref="a1" offset="0s" start="0s" '
            f'duration="60s">{video}{tail}{inside}</clip>')


def pieces(cut):
    return [(Path(p.file).name, p.start, p.end) for p in cut.connected]


def test_what_a_wrapped_clip_holds_is_read():
    sound = '<audio lane="-1" ref="{}" offset="0s" start="0s" duration="60s"/>'
    broll = '<video lane="1" ref="a2" name="b" offset="8s" start="3s" duration="20s"/>'
    # Its own sound, beside the picture or inside it, is not a connected clip.
    for body in (wrapped("", sound.format("a1")), wrapped(sound.format("a1"))):
        cut = cut_of(None, body=body)
        assert (len(cut.main), cut.connected, cut.unread) == (1, [], [])
    # B-roll inside the picture is connected, and shows only while the clip does (5 s to 25 s of it).
    cut = cut_of(None, body=wrapped("", broll, start=5))
    assert [(p.start, p.end) for p in cut.main] == [(5, 25)] and pieces(cut) == [("broll.mov", 3, 20)]
    cut = cut_of(None, body=wrapped("", broll, start=10))
    assert pieces(cut) == [("broll.mov", 5, 23)]
    # Sound from another file is that file's, and does not hide the picture.
    cut = cut_of(None, body=wrapped("", sound.format("a2")))
    assert len(cut.main) == 1 and cut.unread == [] and pieces(cut) == [("broll.mov", 0, 20)]


def test_a_clip_can_wrap_an_asset_clip_or_a_storyline():
    inner = '<asset-clip ref="a1" offset="0s" start="0s" duration="60s"/>'
    cut = cut_of(None, body=f'<clip name="t" offset="0s" start="10s" duration="20s">{inner}</clip>')
    assert [(p.start, p.end) for p in cut.main] == [(10, 30)] and cut.no_source == 0
    cut = cut_of(None, body=f'<clip name="t" offset="0s" start="10s" duration="20s"><spine>{inner}</spine></clip>')
    assert cut.main == [] and [u.name for u in cut.unread] == ["t"] and str(TALK.path) in cut.unread[0].cover


def test_a_moved_block_names_every_file_and_only_what_moved():
    def spine(*rows):
        return "".join(sim.clips(TALK if a == "a1" else OTHER, r((x, y)), a) for a, x, y in rows)
    order = [("a1", 0, 30), ("a1", 30, 33), ("a1", 40, 42), ("a2", 5, 9), ("a1", 50, 54)]
    rough = cut_of(None, body=spine(*order))
    move, = ec.find_moves(rough, cut_of(None, body=spine(*order[1:], order[0])))
    talk, broll = str(TALK.path), str(OTHER.path)
    assert move.parts == ((talk, 30, 33), (talk, 40, 42), (broll, 5, 9), (talk, 50, 54)) and move.length == 13 and move.earlier


def test_source_an_unread_clip_may_play_is_not_called_moved():
    fast = f'<asset-clip ref="a1" name="fast" start="0s" duration="10s">{MAP}</asset-clip>'
    rough, finished = cut_of(r((0, 20), (20, 60))), cut_of(None, body=sim.clips(TALK, r((20, 60), (0, 20))) + fast)
    move, = ec.find_moves(cut_of(r((0, 20), (20, 60))), cut_of(r((20, 60), (0, 20))))
    assert move.parts == ((str(TALK.path), 0, 20),)
    assert finished.unread[0].cover == {str(TALK.path): [(0, 20)]}
    assert ec.find_moves(rough, finished) == []


def test_the_same_cut_under_another_name_is_not_two_cuts(tmp_path):
    rough = sim.write_cut(tmp_path / "r.fcpxml", TALK, r((0, 60)))
    done = sim.write_cut(tmp_path / "x.fcpxml", TALK, r((0, 10), (12, 60)))
    (tmp_path / "copy.fcpxml").write_text(Path(done).read_text())
    again = sim.write_cut(tmp_path / "exported again.fcpxml", TALK, r((0, 10), (12, 60)))
    bundle = tmp_path / "x.fcpxmld"
    bundle.mkdir()
    (bundle / "Info.fcpxml").write_text(Path(done).read_text().replace('project name="x"', 'project name="y"'))
    for one, two in ((done, done), (str(tmp_path / "." / "x.fcpxml"), done), (done, str(tmp_path / "copy.fcpxml")), (done, again),
                     (str(bundle), str(bundle / "Info.fcpxml")), (done, str(bundle))):
        text = call("organize", "learn_from_edit", rough=[rough, rough], finished=[one, two])[0].text
        assert "listed twice" in text, (one, two, text)
    other = sim.write_cut(tmp_path / "other.fcpxml", TALK, r((0, 10), (13, 60)))
    assert len(learn([rough, rough], [done, other])[1]["cuts"]) == 2


def test_media_copied_into_the_library_is_the_same_file():
    rough, finished = cut_of(r((0, 60))), cut_of(r((0, 24), (30, 60)), sim.Talk(Path("/lib/talk.wav"), F(60), [], 0, 0))
    (said,) = ec.match_files(rough, finished)
    assert "talk.wav" in said and compared(rough, finished).removed == 6
    # A different length is a different file.
    other = cut_of(r((0, 24)), sim.Talk(Path("/lib/talk.wav"), F(50), [], 0, 0))
    assert ec.match_files(rough, other) == []


# -- against the real tool -----------------------------------------------------------

@pytest.fixture(scope="module")
def talks(tmp_path_factory):
    if shutil.which("ffmpeg") is None:
        pytest.skip("ffmpeg not installed")
    d = tmp_path_factory.mktemp("talks")
    return [sim.make_talk(d, f"t{i}", 40 + i, sentences=14, floor_db=f, speech_db=s, origin=o)
            for i, (f, s, o) in enumerate([(-55, -10, 0), (-44, -8, 3600), (-62, -14, 0), (-50, -6, 3600)])]


def ranges_in(path):
    return ec.merge((p.start, p.end) for p in ec.read_cut(safe_parse(str(path)).getroot()).main)


def silences_of(talk, *levels):
    return {F(level): ec.merge((F(str(a)), F(str(b))) for a, b in detect_silence(str(talk.path), level, 0.1))
            for level in levels}


@needs_ffmpeg
def test_a_longer_minimum_is_a_filter_on_the_same_runs(talks):
    for level in (-50, -30):
        for shortest in (0.35, 0.8):
            real = detect_silence(str(talks[0].path), level, shortest)
            kept = [(float(a), float(b)) for a, b in silences_of(talks[0], level)[F(level)] if b - a >= F(str(shortest))]
            assert real and kept == real


@needs_ffmpeg
@pytest.mark.parametrize("noise_db, min_silence, padding", [(-30, .5, .05), (-40, .35, .12), (-25, .8, 0), (-40, .2, .3)])
def test_predictions_are_the_cuts_the_tool_makes(talks, tmp_path, noise_db, min_silence, padding):
    """A score is worth nothing if the setting then cuts somewhere else."""
    for talk in talks[:2]:
        used = r((2, 21), ("22.5", 35))
        source = sim.write_cut(tmp_path / f"{talk.path.stem}.fcpxml", talk, used)
        out = tmp_path / f"{talk.path.stem}_out.fcpxml"
        call("edit", "remove_media_silence", filepath=source, output_path=str(out), noise_db=noise_db,
             min_silence=min_silence, padding=padding)
        settings = ef.Settings(F(noise_db), F(str(min_silence)), F(str(padding)))
        predicted = ef.predict(used, silences_of(talk, noise_db)[F(noise_db)], settings, FRAME)
        assert predicted and predicted == ec.subtract(used, ranges_in(out))
        # And the table the search reads adds up the same.
        c = ec.compare_file(cut_of(used, talk), cut_of(used, talk), str(talk.path), None)
        c.trims = r((5, 9), (24, 30))
        table = ef._Table([ef.Sample(0, c, silences_of(talk, noise_db), FRAME)], [F(noise_db)], [F(str(min_silence))],
                          [F(str(padding))], False)
        assert table.score((F(noise_db), F(str(min_silence)), F(str(padding))), range(5)) == ef.score_ranges(predicted, c.trims)


# -- proposals ---------------------------------------------------------------------------

AIRY = sim.Editor(after=.22, before=.22, shortest=.6, jitter=.02, miss=.05, drops=1, moves=1, blades=2)


def pair(tmp_path, talk, editor, seed, tag="", tool_first=False):
    rough = sim.write_cut(tmp_path / f"{talk.path.stem}{tag}_rough.fcpxml", talk, sim.whole(talk))
    if tool_first:
        out = str(tmp_path / f"{talk.path.stem}{tag}_tool.fcpxml")
        call("edit", "remove_media_silence", filepath=rough, output_path=out)
        rough = out
    ranges, trims, dropped = sim.edit(talk, editor, seed)
    return rough, sim.write_cut(tmp_path / f"{talk.path.stem}{tag}_done.fcpxml", talk, ranges), trims, dropped


@needs_ffmpeg
def test_learned_settings_beat_the_default_on_a_cut_never_fitted(talks, tmp_path):
    """Fitted on three (one rough already cut by this server), tried on the fourth with the real tool."""
    fitted = [pair(tmp_path, t, AIRY, i, tool_first=i == 1) for i, t in enumerate(talks[:3])]
    text, data = learn([p[0] for p in fitted], [p[1] for p in fitted])
    p = data["proposal"]
    assert p["proposed"] and p["finished_cuts"] == 3 and p["pause_edits"] >= ef.MIN_EDITS
    assert p["with_learned_settings_held_out"]["overlap"] > p["with_current_settings"]["overlap"]
    settings = {row["setting"]: row["proposed"] for row in p["proposed"]}
    assert .15 <= settings["padding"] <= .3
    rough, done, trims, dropped = pair(tmp_path, talks[3], AIRY, 9)
    scores = []
    for tag, args in (("default", {}), ("learned", settings)):
        out = str(tmp_path / f"held_{tag}.fcpxml")
        call("edit", "remove_media_silence", filepath=rough, output_path=out, **args)
        cut = ec.subtract(ec.subtract(sim.whole(talks[3]), ranges_in(out)), dropped)
        scores.append(ef.score_ranges(cut, ec.subtract(trims, dropped)).overlap)
    assert scores[1] > scores[0] + F(1, 10), [float(s) for s in scores]
    assert "Nothing was saved or changed" in text and "| padding |" in text
    assert "\u2014" not in text and "(s)" not in text


@needs_ffmpeg
def test_an_editor_whose_taste_is_the_default_gets_no_proposal(talks, tmp_path):
    rough, done = [], []
    rng = random.Random(3)
    for t in talks[:2]:
        rough.append(sim.write_cut(tmp_path / f"{t.path.stem}.fcpxml", t, sim.whole(t)))
        gone = ef.predict(sim.whole(t), silences_of(t, -30)[F(-30)], NOW, FRAME)
        gone = [(max(F(0), a + rng.choice([-1, 0, 1]) * FRAME), min(t.length, b)) for a, b in gone]
        done.append(sim.write_cut(tmp_path / f"{t.path.stem}_d.fcpxml", t, ec.subtract(sim.whole(t), gone)))
    p = learn(rough, done)[1]["proposal"]
    assert p["pause_edits"] >= ef.MIN_EDITS and p["proposed"] is None and "about as you do" in p["why_not"]
    gain = p["with_learned_settings_held_out"]["overlap"] - p["with_current_settings"]["overlap"]
    assert abs(gain) < .02


@needs_ffmpeg
@pytest.mark.parametrize("tool_first", [False, True])
def test_only_moving_clips_proposes_nothing_about_pauses(talks, tmp_path, tool_first):
    """Also on a rough cut whose pauses this server already took out: those are its cuts, not the editor's."""
    rough, *_ = pair(tmp_path, talks[0], sim.Editor(), 1, tool_first=tool_first)
    kept = ranges_in(rough)
    if not tool_first:
        kept = r((0, 8), (8, 20), (20, talks[0].length))
    done = sim.write_cut(tmp_path / "moved.fcpxml", talks[0], [kept[-1], *kept[:-1]])
    data = learn(rough, done)[1]
    assert data["cuts"][0]["reordered"]["count"] == 1 and data["cuts"][0]["removed"] == "0s"
    p = data["proposal"]
    assert p["pause_edits"] == 0 and p["proposed"] is None and p["more_pause_edits_needed"] == ef.MIN_EDITS


@needs_ffmpeg
def test_too_few_edits_says_how_many_more(talks, tmp_path):
    t = talks[0]
    rough = sim.write_cut(tmp_path / "a.fcpxml", t, sim.whole(t))
    gone = ef.predict(sim.whole(t), silences_of(t, -30)[F(-30)], NOW.with_(padding=F(1, 5)), FRAME)[1:4]
    done = sim.write_cut(tmp_path / "b.fcpxml", t, ec.subtract(sim.whole(t), gone))
    text, data = learn(rough, done)
    p = data["proposal"]
    assert p["proposed"] is None and p["pause_edits"] == 3 and p["more_pause_edits_needed"] == ef.MIN_EDITS - 3
    assert f"so {ef.MIN_EDITS - 3} more" in text


@needs_ffmpeg
def test_every_pause_put_back_is_not_a_setting(talks, tmp_path):
    rough, *_ = pair(tmp_path, talks[0], AIRY, 1, tool_first=True)
    done = sim.write_cut(tmp_path / "back.fcpxml", talks[0], sim.whole(talks[0]))
    p = learn(rough, done)[1]["proposal"]
    assert p["proposed"] is None and "put every pause back" in p["why_not"]


@needs_ffmpeg
def test_the_score_shown_is_from_pauses_not_used_to_choose(talks, tmp_path):
    """Cuts of opposite tastes: settings fitted to all of them describe the
    lot better than settings chosen from the others describe each."""
    samples = []
    tight, airy = sim.Editor(after=.02, before=.02, shortest=.2), sim.Editor(after=.45, before=.45, shortest=1)
    for i, editor in enumerate((tight, airy, airy)):
        rough, done, *_ = pair(tmp_path, talks[i], editor, i)
        silences = silences_of(talks[i], *ef.LEVELS)
        level = ef.speech_level(silences, talks[i].length)
        change = ec.compare_file(*(ec.read_cut(safe_parse(p).getroot()) for p in (rough, done)),
                                 str(talks[i].path), silences[level])
        samples.append(ef.Sample(i, change, silences, FRAME))
    p = ef.propose(samples, NOW)
    table = ef._Table(samples, [F(level) for level in ef.LEVELS], ef.LENGTHS, ef.PADDINGS, True)
    by_hand = [table.score(tuple(getattr(table.best(NOW, [g for g in range(3) if g != f]), k)
                                 for k in ef.KEYS), [f]) for f in range(3)]
    assert p.then == ef.Score(*(sum(getattr(s, k) for s in by_hand) for k in ("predicted", "real", "both")))
    assert p.fitted - p.then.overlap > F(1, 50), (float(p.fitted), float(p.then.overlap))


@needs_ffmpeg
def test_no_silence_is_on_both_sides_of_the_split(talks, tmp_path):
    """With one or two cuts the pauses are split into fifths. At a loud level one silence can run
    from a pause through quiet speech into the next: chosen on one side, scored on the other."""
    rough, done, *_ = pair(tmp_path, talks[3], AIRY, 1)
    silences = silences_of(talks[3], *ef.LEVELS)
    # A quiet talker: from -25 dB up, whole sentences read as silence.
    silences[F(-25)] = silences[F(-20)] = ec.merge([(a, a + 11) for a in map(F, range(0, 40, 13))] + silences[F(-30)])
    change = ec.compare_file(*(ec.read_cut(safe_parse(p).getroot()) for p in (rough, done)), str(talks[3].path),
                             silences[ef.speech_level(silences, talks[3].length)])
    sample = ef.Sample(0, change, silences, FRAME)
    levels, (borders,) = ef._split([sample], [F(level) for level in ef.LEVELS])
    assert len(borders) + 1 >= ef.MIN_EDITS and F(-30) in levels
    for a, b in [q for level in levels for q in silences[level]] + change.trims:
        assert not any(a - FRAME / 2 < t < b + FRAME / 2 for t in borders), (float(a), float(b))
    table = ef._Table([sample], [F(level) for level in ef.LEVELS], ef.LENGTHS, ef.PADDINGS, False)
    assert table.levels == levels and F(-20) not in levels
    # With every setting equally good the nearest to today's wins, but never a level that was ruled out.
    table.score = lambda key, folds: ef.Score(F(1), F(1), F(1))
    assert table.best(NOW.with_(noise_db=F(-20)), range(5)).noise_db == max(levels)


def test_pauses_that_cannot_be_split_get_no_score():
    """The file is quiet from end to end at every level, so nothing separates the pauses."""
    c = compared(cut_of(r((0, 60))), cut_of(r((0, 60))), [])
    c.pauses = [ec.Pause(F(i), F(i + 1), F(1), F(0), "cut") for i in range(12)]
    c.trims = r((0, 5))
    p = ef.propose([ef.Sample(0, c, {F(level): r((0, 60)) for level in ef.LEVELS}, FRAME)], NOW)
    assert p.settings is None and p.then is None and "cannot be split" in p.why


@needs_ffmpeg
def test_one_setting_left_alone_is_scored_on_pauses_held_out(talks, tmp_path):
    samples = []
    for i, air in enumerate((.35, .15, .2)):    # tastes differ, so what is left out changes the choice
        rough, done, *_ = pair(tmp_path, talks[i], sim.Editor(after=air, before=air, shortest=.8), i)
        silences = silences_of(talks[i], *ef.LEVELS)
        change = ec.compare_file(*(ec.read_cut(safe_parse(p).getroot()) for p in (rough, done)), str(talks[i].path),
                                 silences[ef.speech_level(silences, talks[i].length)])
        samples.append(ef.Sample(i, change, silences, FRAME))
    p = ef.propose(samples, NOW)
    table = ef._Table(samples, [F(level) for level in ef.LEVELS], ef.LENGTHS, ef.PADDINGS, True)
    assert "padding" in p.left_alone
    in_sample = []
    for key, shown in p.left_alone.items():
        parts = []
        for held in range(3):
            chosen = table.best(NOW, [f for f in range(3) if f != held]).with_(**{key: getattr(NOW, key)})
            parts.append(table.score(tuple(getattr(chosen, k) for k in ef.KEYS), [held]))
        assert shown == ef.Score(*(sum(getattr(s, k) for s in parts) for k in ("predicted", "real", "both"))).overlap
        back = p.settings.with_(**{key: getattr(NOW, key)})
        in_sample.append(table.score(tuple(getattr(back, k) for k in ef.KEYS), range(3)).overlap)
    assert in_sample != list(p.left_alone.values())


def test_a_short_minimum_is_measured_as_short_as_it_is(tmp_path, heard):
    project, asked = heard
    call("organize", "learn_from_edit", rough=project, finished=project, min_silence=0.05)
    assert {length for _, length in asked} == {0.05}
    asked.clear()
    call("organize", "learn_from_edit", rough=project, finished=project, min_silence=0.7)
    assert {length for _, length in asked} == {float(ef.SHORTEST)}


def test_a_poor_match_is_not_called_a_match():
    """Pauses cut at random: nothing predicts them, and the reply must not say today's settings do."""
    rng = random.Random(8)
    pauses = [(F(10 * i), F(10 * i) + F(rng.randint(12, 30), 10)) for i in range(1, 40)]
    talk = sim.Talk(Path("/nowhere/long.wav"), F(400), [], 0, 0)
    gone = [p for p in pauses if rng.random() < .5]
    c = compared(cut_of(r((0, 400)), talk), cut_of(ec.subtract(r((0, 400)), gone), talk), pauses, str(talk.path))
    p = ef.propose([ef.Sample(0, c, {F(-30): pauses}, FRAME)], NOW)
    assert p.edits == len(gone) and p.now.overlap < F(3, 4)
    assert p.settings is None and "already cut pauses about as you do" not in p.why


@needs_ffmpeg
def test_learning_writes_nothing(talks, tmp_path, monkeypatch):
    import socket

    def no_network(*a, **k):
        raise AssertionError("learn_from_edit opened a connection")

    rough, done, *_ = pair(tmp_path, talks[0], AIRY, 1)
    folders = [tmp_path, talks[0].path.parent]

    def snapshot():
        return {p: p.stat().st_mtime_ns for f in folders for p in f.rglob("*") if p.is_file() and "index.db" not in p.name}

    before = snapshot()
    monkeypatch.setattr(socket.socket, "connect", no_network)
    _, data = learn(rough, done)
    assert data["proposal"]["saved"] is False and snapshot() == before
    assert not (tmp_path / "profiles").exists()


@needs_ffmpeg
def test_a_transcript_names_what_was_said(talks, tmp_path):
    t = talks[0]
    a, b = t.speech[4]
    words = [{"word": w, "start": float(s), "end": float(e)} for w, (s, e) in zip(
        ("keep", "drop", "this", "keep"),
        ((a - 3, a - F("2.9")), (a, a + F(1, 5)), (b - F(1, 5), b), (b + 3, b + F("3.1"))))]
    path = tmp_path / "t.json"
    path.write_text(json.dumps({"source": "t0.wav", "words": words}))
    rough = sim.write_cut(tmp_path / "a.fcpxml", t, sim.whole(t))
    done = sim.write_cut(tmp_path / "b.fcpxml", t, ec.subtract(sim.whole(t), [(sim._grid(a), sim._grid(b))]))
    text, data = learn(rough, done, transcript=str(path))
    assert data["cuts"][0]["taken_out"]["rows"][0]["words"] == "drop this" and '"drop this"' in text


def test_missing_media_still_reports_and_says_why_it_cannot_propose(tmp_path):
    rough = sim.write_cut(tmp_path / "a.fcpxml", TALK, r((0, 60)))
    done = sim.write_cut(tmp_path / "b.fcpxml", TALK, r((0, 24), (30, 60)))
    text, data = learn(rough, done)
    cut = data["cuts"][0]
    assert cut["taken_out"]["count"] == 1 and "media not found" in cut["pauses_not_judged"][0]
    assert data["proposal"]["proposed"] is None and "Pauses not judged" in text
    # With a transcript the pauses are judged, but nothing can be tested on sound that is not there.
    words = [{"word": "w", "start": float(a), "end": float(b)} for a, b in r((0, 10), (12, 20), (23, 60))]
    (tmp_path / "t.json").write_text(json.dumps({"source": "talk.wav", "words": words}))
    done = sim.write_cut(tmp_path / "c.fcpxml", TALK, r((0, "10.1"), (12, 60)))
    p = learn(rough, done, transcript=str(tmp_path / "t.json"))[1]
    assert p["cuts"][0]["pauses"]["cut_or_shortened"] == 1
    assert "could not be measured here" in p["proposal"]["why_not"]


def test_the_reply_names_unread_clips(tmp_path):
    rough = sim.write_cut(tmp_path / "a.fcpxml", TALK, r((0, 60)))
    done = tmp_path / "b.fcpxml"
    done.write_text(sim.document(sim.clips(TALK, r((0, 20))) + '<mc-clip ref="m1" name="Two cams" offset="20s" '
                                 'duration="20s"/>' + sim.clips(TALK, r((40, 60))), [TALK], extra=MULTI))
    text, data = learn(rough, str(done))
    assert "Two cams: multicam clip" in text
    assert data["cuts"][0]["could_not_read"]["rows"] == [
        {"cut": "finished", "clip": "Two cams", "reason": "multicam clip", "files": ["talk.wav"],
         "files_left_out_whole": []}]


@pytest.mark.parametrize("args, said", [
    ({"rough": ["a", "b"], "finished": ["c"]}, "one finished cut for each rough"),
    ({"rough": "a", "finished": 3}, "must be a file path"),
    ({"rough": "a", "finished": "b", "transcript": ["x", "y"]}, "one path per cut"),
])
def test_bad_calls_are_refused_in_plain_words(args, said):
    assert said in call("organize", "learn_from_edit", **args)[0].text


# -- second review round ---------------------------------------------------------------

REPO = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("name", ["sample", "music-video"])
def test_the_example_projects_have_no_edits_against_themselves(name):
    says_nothing_of_itself(ec.read_cut(safe_parse(str(REPO / "examples" / f"{name}.fcpxml")).getroot()))


def test_repeated_source_is_not_a_move():
    cut_of(r((0, 20), (20, 40), (0, 20)))          # against itself, in cut_of
    rng = random.Random(4)
    for _ in range(60):
        rows = [(a := rng.randint(0, 50), a + rng.randint(1, 9)) for _ in range(rng.randint(1, 12))]
        cut_of(r(*rows))
    rough = cut_of(r((0, 20), (20, 40), (0, 20)))
    # The first use went; the second did not move.
    assert ec.find_moves(rough, cut_of(r((20, 40), (0, 20)))) == []
    # Used once more than before is a repeat, not a move.
    assert ec.find_moves(cut_of(r((0, 20), (20, 40))), rough) == []
    # And with repeats about, a real move is still one.
    rough = cut_of(r((0, 9), (20, 30), (0, 9), (40, 45), (50, 60)))
    move, = ec.find_moves(rough, cut_of(r((40, 45), (0, 9), (20, 30), (0, 9), (50, 60))))
    assert move.parts == ((str(TALK.path), 40, 45),) and move.earlier


def test_speech_cut_beside_a_pause_already_gone_is_not_a_pause():
    quiet = r((10, 14))
    rough = cut_of(r((0, "10.05"), ("13.95", 60)))
    c = compared(rough, cut_of(r((0, "8.85"), ("13.95", 60))), quiet)
    assert c.taken_out == [(F("8.85"), F("10.05"))] and c.trims == [(F("10.05"), F("13.95"))]
    assert c.pauses == [] and c.edits == 0
    # Tightening the same pause by a clipped word tail still is one.
    c = compared(rough, cut_of(r((0, "9.9"), ("13.95", 60))), quiet)
    assert c.taken_out == [] and [(p.change, p.after) for p in c.pauses] == [("cut", F("-0.1"))]


def test_two_cuts_in_one_pause_keep_what_is_beside_the_speech():
    c = compared(cut_of(r((0, 60))), cut_of(r((0, "10.1"), ("10.5", "10.9"), ("12.8", 60))), r((10, 13)))
    assert [(p.after, p.before) for p in c.pauses] == [(F("0.1"), F("0.2"))]


def test_a_cut_that_only_moved_is_not_the_shortest_pause_cut():
    c = compared(cut_of(r((0, 10), ("10.5", 60))), cut_of(r((0, "10.3"), ("10.8", 60))), r((10, 11)))
    facts = learn_tools._pause_facts({"files": [c]})
    assert facts["cut_moved"] == 1 and facts["shortest_cut"] is None


def test_only_sound_in_step_with_the_picture_is_its_own():
    def audio(**at):
        return '<audio ref="a1" ' + " ".join(f'{k}="{v}"' for k, v in at.items()) + "/>"
    connected = {"later in the file": audio(lane=-2, offset="5s", start="40s", duration="6s"),
                 "in step but short": audio(lane=-2, offset="5s", start="5s", duration="6s"),
                 "above the picture": audio(lane=1, offset="0s", start="0s", duration="60s")}
    for why, a in connected.items():
        cut = cut_of(None, body=wrapped("", a))
        assert len(cut.main) == len(cut.connected) == 1, why
    own = audio(lane=-1, offset="0s", start="0s", duration="60s")
    assert cut_of(None, body=wrapped("", own + own.replace("-1", "-2"))).connected == []
    # On a timecoded file, with and without the starts written out.
    for start in ('start="3600s"', ""):
        for offset in ("3600s",) if start else ("3600s", "0s"):
            body = (f'<clip name="t" offset="0s" start="3610s" duration="20s"><video ref="a1" offset="3600s" {start} '
                    f'duration="60s"><audio lane="-1" ref="a1" offset="{offset}" {start} duration="60s"/></video></clip>')
            cut = cut_of(None, CODED, body=body)
            assert [(p.start, p.end) for p in cut.main] == [(10, 30)] and cut.connected == [], (start, offset)


@pytest.mark.parametrize("speed", ["", MAP])
def test_a_clip_connected_to_the_sound_half_is_not_removed(speed):
    hung = '<asset-clip lane="1" ref="a2" name="b" offset="2s" start="7s" duration="3s"/>'
    own = f'<audio lane="-1" ref="a1" offset="0s" start="0s" duration="60s">{speed}{hung}</audio>'
    for body in (wrapped("", own), wrapped(own)):
        cut = cut_of(None, body=body)
        if speed:       # unread as a whole: what hangs inside might be playing
            assert ec.within(cut.unread[0].cover[str(OTHER.path)], (F(7), F(10))) == r((7, 10))
        else:
            assert pieces(cut) == [("broll.mov", 7, 10)]


def test_what_is_inside_a_clip_shows_only_while_the_clip_does():
    item = '<asset-clip ref="a2" offset="{}s" start="{}s" duration="{}s"{}/>'
    story = '<spine lane="1" offset="15s">' + item.format(0, 1, 8, "") + item.format(8, 30, 9, "") + "</spine>"
    assert pieces(cut_of(None, body=wrapped("", story))) == [("broll.mov", 1, 6)]
    assert pieces(cut_of(None, body=wrapped("", story, start=5))) == [("broll.mov", 1, 9), ("broll.mov", 30, 32)]
    # Hung on something that is itself outside the clip's window.
    nested = item.format(40, 0, 5, ' lane="1"').replace("/>", ">" + item.format(0, 50, 5, ' lane="1"') + "</asset-clip>")
    assert pieces(cut_of(None, body=wrapped("", nested))) == []
    # A clip connected to the wrapper itself is an ordinary connected clip: it plays past its parent's end.
    assert pieces(cut_of(None, body=wrapped(item.format(15, 0, 30, ' lane="1"')))) == [("broll.mov", 0, 30)]


def test_different_cuts_are_not_the_same_cut():
    def compound(ref):
        extra = "".join(f'<media id="m{i}" name="m"><sequence format="r1"><spine>{sim.clips(t, r((0, 10)), f"a{i}")}'
                        '</spine></sequence></media>' for i, t in ((1, TALK), (2, OTHER)))
        return cut_of(None, body=f'<ref-clip ref="{ref}" name="c" duration="10s"/>', extra=extra)
    same = learn_tools._what_plays
    assert same(compound("m1")) != same(compound("m2")) and same(compound("m1")) == same(compound("m1"))
    elsewhere = sim.Talk(Path("/other/talk.wav"), F(60), [], -50, -10)
    assert same(cut_of(r((0, 60)))) != same(cut_of(r((0, 60)), elsewhere))
    assert same(cut_of(r((0, 20), (20, 60)))) == same(cut_of(r((0, 60))))
    assert same(cut_of(r((0, 20), (30, 60)))) != same(cut_of(r((0, 60))))


def test_a_bundle_is_read_only_inside_itself(tmp_path):
    rough = sim.write_cut(tmp_path / "r.fcpxml", TALK, r((0, 60)))
    bundle = tmp_path / "x.fcpxmld"
    bundle.mkdir()
    text = call("organize", "learn_from_edit", rough=rough, finished=str(bundle))[0].text
    assert "Invalid bundle (no Info.fcpxml)" in text
    (bundle / "Info.fcpxml").symlink_to(rough)
    text = call("organize", "learn_from_edit", rough=rough, finished=str(bundle))[0].text
    assert "points outside the bundle" in text
    (bundle / "Info.fcpxml").unlink()
    (bundle / "Info.fcpxml").write_text(Path(rough).read_text())
    assert "# What you changed" in learn(rough, str(bundle))[0]


def test_a_transcript_that_cannot_be_this_files_is_refused(tmp_path):
    rough = sim.write_cut(tmp_path / "r.fcpxml", TALK, r((0, 60)))
    done = sim.write_cut(tmp_path / "f.fcpxml", TALK, r((0, 20), (30, 60)))
    path = tmp_path / "notes.json"

    def ask(**doc):
        path.write_text(json.dumps(doc))
        return call("organize", "learn_from_edit", rough=rough, finished=done, transcript=str(path))[0].text
    word = [{"word": "hi", "start": 20.5, "end": 29}]
    assert "has no words in it" in ask(source="talk.wav", words=[])
    text = ask(source="other.wav", words=word)
    assert "was made from other.wav" in text and "talk.wav" in text
    assert '"hi"' in ask(source="talk.wav", words=word) and '"hi"' in ask(words=word)


def test_levels_left_out_of_the_search_are_said():
    """Speech at -25 dB: louder levels hear one long silence, so the search leaves them out."""
    pauses = [(F(10 * i), F(10 * i + 2)) for i in range(1, 40)]
    talk = sim.Talk(Path("/nowhere/long.wav"), F(400), [], -50, -25)
    trims = [(a + F(3, 10), b - F(3, 10)) for a, b in pauses]
    c = ec.compare_file(cut_of(r((0, 400)), talk), cut_of(ec.subtract(r((0, 400)), trims), talk), str(talk.path), pauses)
    p = ef.propose([ef.Sample(0, c, {F(v): r((0, 400)) if v > -30 else pauses for v in ef.LEVELS}, FRAME)], NOW)
    assert p.settings is not None and p.not_searched == (-25, -20)
    assert "Not searched: noise_db -25, -20." in learn_tools._proposal_text(p, (None, None), False)
    assert learn_tools._proposal_data(p)["noise_levels_not_searched"] == [-25.0, -20.0]
    p = ef.propose([ef.Sample(0, c, {F(v): pauses for v in ef.LEVELS}, FRAME)], NOW)
    assert p.not_searched == () and "Not searched" not in learn_tools._proposal_text(p, (None, None), False)


def test_a_folder_is_private_from_the_start_and_a_profile_never_missing(tmp_path, monkeypatch):
    old = os.umask(0)
    try:
        monkeypatch.setattr(ep.os, "chmod", lambda *a, **k: pytest.fail("a mode set after the fact"))
        ep.save("x", {"padding": 0.1})
    finally:
        os.umask(old)
    path = tmp_path / "profiles" / "x.json"
    assert [stat.S_IMODE(p.stat().st_mode) for p in (path.parent, path)] == [0o700, 0o600]
    real, seen = os.replace, []

    def replace(a, b):
        seen.append(json.loads(Path(b).read_text())["settings"])
        real(a, b)
    monkeypatch.setattr(ep.os, "replace", replace)
    _, moved = ep.save("x", {"padding": 0.2}, replace=True)
    assert seen == [{"padding": 0.1}] == [json.loads(moved.read_text())["settings"]]
    assert ep.load("x")["settings"] == {"padding": 0.2} and stat.S_IMODE(moved.stat().st_mode) == 0o600


# -- profiles ----------------------------------------------------------------------------------

def test_a_profile_is_private_and_goes_aside_when_deleted(tmp_path):
    text = call("organize", "save_edit_profile", name="Talks", noise_db=-40, padding=0.2, note="six interviews")[0].text
    path = tmp_path / "profiles" / "talks.json"
    assert str(path) in text
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert "talks: noise_db -40 dB, padding 0.2s. six interviews" in call("organize", "list_edit_profiles")[0].text
    assert "there is already a profile" in call("organize", "save_edit_profile", name="talks", padding=0.3)[0].text
    assert ep.load("talks")["settings"] == {"noise_db": -40.0, "padding": 0.2}
    call("organize", "save_edit_profile", name="talks", padding=0.3, replace=True)
    assert ep.load("talks")["settings"] == {"padding": 0.3}
    call("organize", "delete_edit_profile", name="talks")
    assert not path.exists() and call("organize", "list_edit_profiles")[0].text.startswith("0 profiles")
    aside = sorted((path.parent / "deleted").iterdir())
    assert sorted(json.loads(p.read_text())["settings"]["padding"] for p in aside) == [0.2, 0.3]
    assert all(stat.S_IMODE(p.stat().st_mode) == 0o600 for p in aside)


def test_a_folder_that_was_already_there_keeps_its_mode(tmp_path, monkeypatch):
    shared = tmp_path / "shared"
    (shared / "deleted").mkdir(parents=True)
    os.chmod(shared, 0o755)
    os.chmod(shared / "deleted", 0o755)
    monkeypatch.setenv("FCP_MCP_PROFILES", str(shared))
    ep.save("x", {"padding": 0.1})
    moved = ep.delete("x")
    assert [stat.S_IMODE(p.stat().st_mode) for p in (shared, shared / "deleted", moved)] == [0o755, 0o755, 0o600]
    monkeypatch.setenv("FCP_MCP_PROFILES", str(shared / "new" / "deep"))
    ep.save("x", {"padding": 0.1})
    assert [stat.S_IMODE(p.stat().st_mode) for p in (shared, shared / "new", shared / "new" / "deep")] == [
        0o755, 0o700, 0o700]


@pytest.mark.parametrize("name", ["../x", "a/b", "", ".hidden", "x" * 41, 7, "a\n"])
def test_a_name_that_is_not_a_plain_word_is_refused(name, tmp_path):
    with pytest.raises(ValueError, match="profile name"):
        ep.save(name if name != "a\n" else "a\nb", {"padding": 0.1})
    assert not list(tmp_path.rglob("*.json"))


@pytest.mark.parametrize("bad", [{"noise_db": 5}, {"min_silence": 0}, {"padding": 6}, {"padding": True},
                                 {"padding": "nan"}, {}])
def test_values_the_silence_actions_would_refuse_are_not_saved(bad, tmp_path):
    with pytest.raises(ValueError):
        ep.save("x", bad)
    assert not list(tmp_path.rglob("*.json"))


def test_profiles_can_be_off_or_unreadable(tmp_path, monkeypatch):
    ep.save("x", {"padding": 0.1})
    (tmp_path / "profiles" / "broken.json").write_text('{"settings": {"padding": 99}}')
    assert "1 file could not be read" in call("organize", "list_edit_profiles")[0].text
    with pytest.raises(ValueError, match="cannot be read"):
        ep.load("broken")
    monkeypatch.setenv("FCP_MCP_PROFILES", "off")
    assert "Profiles are off" in call("organize", "list_edit_profiles")[0].text
    assert "Profiles are off" in call("organize", "save_edit_profile", name="y", padding=0.1)[0].text


def test_the_default_place_is_under_the_home_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("FCP_MCP_PROFILES")
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    os.mkdir(tmp_path / "home")
    ep.save("x", {"padding": 0.1})
    assert (tmp_path / "home" / ".fcp-mcp" / "profiles" / "x.json").is_file()


@pytest.fixture
def heard(monkeypatch, tmp_path):
    """A 60 s file with one silence; the settings each scan asked for."""
    asked = []

    def fake(path, noise_db, min_duration):
        asked.append((noise_db, min_duration))
        return [(10.0, 12.0)]

    monkeypatch.setattr(server, "detect_silence", fake)
    (tmp_path / "talk.wav").write_bytes(b"x")
    talk = sim.Talk(tmp_path / "talk.wav", F(60), [], 0, 0)
    return sim.write_cut(tmp_path / "a.fcpxml", talk, sim.whole(talk)), asked


def test_a_profile_is_used_only_when_named(heard, tmp_path):
    project, asked = heard
    call("organize", "save_edit_profile", name="talks", noise_db=-42, min_silence=0.8, padding=0.25)
    plain = call("edit", "remove_media_silence", filepath=project, output_path=str(tmp_path / "p.fcpxml"))[0].text
    assert asked == [(-30.0, 0.5)] and "Profile" not in plain and "padding 0.05s" in plain
    named = call("edit", "remove_media_silence", filepath=project, output_path=str(tmp_path / "n.fcpxml"),
                 profile="talks")[0].text
    assert asked[-1] == (-42.0, 0.8)
    assert ("**Profile**: talks: noise_db -42 (from the profile), min_silence 0.8 (from the profile), "
            "padding 0.25 (from the profile)") in named
    assert ec.subtract(r((0, 60)), ranges_in(tmp_path / "n.fcpxml")) == [(F(308, 30), F(352, 30))]
    seen = call("diagnose", "detect_media_silence", filepath=project, profile="talks", noise_db=-35)[0].text
    assert asked[-1] == (-35.0, 0.8)
    assert "noise_db -35 (from this call), min_silence 0.8 (from the profile)" in seen


def test_without_a_profile_values_are_read_as_they_always_were(heard, tmp_path):
    """Before profiles, a value went straight through float(): true was 1 and null was an error."""
    project, asked = heard
    out = tmp_path / "p.fcpxml"
    text = call("edit", "remove_media_silence", filepath=project, output_path=str(out), padding=True)[0].text
    assert "No silence found" in text and not out.exists()  # a second off each side of a 2 s silence
    for key in ("noise_db", "min_silence", "padding"):
        asked.clear()
        text = call("edit", "remove_media_silence", filepath=project, output_path=str(out), **{key: None})[0].text
        assert "TypeError" in text and asked == [], text
    call("organize", "save_edit_profile", name="t", padding=0.2)
    with pytest.raises(ValueError, match="must be a number"):
        ep.settings_for({"profile": "t", "padding": True}, ("padding",))
    assert ep.settings_for({"profile": "t", "padding": None}, ("padding",))[0] == {"padding": 0.2}


def test_naming_a_profile_that_is_not_there_stops_the_edit(heard, tmp_path):
    project, asked = heard
    text = call("edit", "remove_media_silence", filepath=project, profile="nope")[0].text
    assert "no profile named 'nope'" in text and asked == []
    assert not list(tmp_path.glob("*_silence_removed*"))


def test_half_a_frame_rounds_as_the_cutter_rounds_it(heard, tmp_path):
    """10.25 s and 11.75 s are both half frames at 30 fps: they go to the even one, 308 and 352."""
    project, _ = heard
    call("edit", "remove_media_silence", filepath=project, output_path=str(tmp_path / "h.fcpxml"), padding=0.25)
    cut = ec.subtract(r((0, 60)), ranges_in(tmp_path / "h.fcpxml"))
    settings = NOW.with_(padding=F(1, 4))
    assert cut == [(F(308, 30), F(352, 30))] == ef.predict(r((0, 60)), r((10, 12)), settings, FRAME)
    c = compared(cut_of(r((0, 60))), cut_of(r((0, 60))), None)
    c.trims = cut
    table = ef._Table([ef.Sample(0, c, {F(-30): r((10, 12))}, FRAME)], [F(-30)], [F(1, 2)], [F(1, 4)], False)
    assert table.score((F(-30), F(1, 2), F(1, 4)), range(5)) == ef.Score(F(44, 30), F(44, 30), F(44, 30))
