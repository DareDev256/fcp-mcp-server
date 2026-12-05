"""Every operation that takes a media ``src`` confines it to FCP_PROJECTS_DIRS,
and push_to_fcp never copies a bundle member that resolves outside the bundle."""

import asyncio
import json
import shutil
import subprocess
from pathlib import Path

import pytest

import server
from fcpxml import live

PROJECT = (
    '<fcpxml version="1.13"><resources>'
    '<format id="r1" frameDuration="1/30s" width="320" height="240"/>'
    '<asset id="r2" name="a" start="0s" duration="10s" format="r1" hasVideo="1">'
    '<media-rep kind="original-media" src="file:///synthetic.mov"/></asset></resources>'
    '<library><event name="E"><project name="P"><sequence format="r1" duration="10s"><spine>'
    '<asset-clip ref="r2" name="a" offset="0s" start="0s" duration="10s"/>'
    '</spine></sequence></project></event></library></fcpxml>'
)
REFUSED = "escapes the allowed roots"


def _video(path):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=320x240:rate=30",
                    "-t", "1", "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.fixture
def box(tmp_path, monkeypatch):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])
    monkeypatch.setattr(server, "PROJECTS_DIR", str(root))
    # A file:// URL or ~ path checked as a literal relative path would land in here.
    monkeypatch.chdir(root)
    (root / "in.fcpxml").write_text(PROJECT)
    return root, outside


def _spellings(kind, outside, monkeypatch):
    target = outside / "secret.mp4"
    target.write_bytes(b"synthetic")
    if kind == "path":
        return str(target)
    if kind == "url":
        return target.as_uri()
    if kind == "short_url":
        return "file:" + str(target)
    if kind == "home":
        monkeypatch.setenv("HOME", str(outside))
        return "~/secret.mp4"
    # root/link/../secret.mp4 reads outside/secret.mp4 but collapses to root/secret.mp4
    (outside / "sub").mkdir()
    (Path.cwd() / "link").symlink_to(outside / "sub", target_is_directory=True)
    return str(Path.cwd() / "link") + "/../secret.mp4"


def _call(op, root, src):
    base = {"filepath": str(root / "in.fcpxml"), "output_path": str(root / "out.fcpxml")}
    if op == "insert_clip":
        args = {**base, "position": "end", "src": src}
        handler = server.handle_insert_clip
    elif op == "add_connected_clip":
        args = {**base, "parent_clip_id": "a", "src": src}
        handler = server.handle_add_connected_clip
    elif op == "apply_template":
        args = {"template_name": "intro_outro", "output_path": str(root / "out.fcpxml"),
                "clips": {name: {"src": src} for name in ("intro_card", "main_content", "end_card")}}
        handler = server.TOOL_HANDLERS["apply_template"]
    elif op == "add_audio":
        args = {**base, "src": src}
        handler = server.TOOL_HANDLERS["add_audio"]
    else:
        args = {**base, "clip_path": "/fcpxml[1]/library[1]/event[1]/project[1]/sequence[1]/spine[1]/asset-clip[1]",
                "src": src}
        handler = server.TOOL_HANDLERS["replace_media"]
    return asyncio.run(handler(args))


OPS = ["insert_clip", "add_connected_clip", "apply_template", "add_audio", "replace_media"]


@pytest.mark.parametrize("kind", ["path", "url", "short_url", "home", "dotdot"])
@pytest.mark.parametrize("op", OPS)
def test_src_outside_the_read_roots_is_refused(box, monkeypatch, op, kind):
    root, outside = box
    src = _spellings(kind, outside, monkeypatch)
    with pytest.raises(ValueError, match=REFUSED):
        _call(op, root, src)
    assert not (root / "out.fcpxml").exists()


@pytest.mark.parametrize("as_url", [False, True])
@pytest.mark.parametrize("op", ["insert_clip", "add_connected_clip", "apply_template"])
def test_src_inside_the_read_roots_still_works(box, op, as_url):
    root, _ = box
    clip = _video(root / "my clip.mp4")
    _call(op, root, clip.as_uri() if as_url else str(clip))
    assert clip.as_uri() in (root / "out.fcpxml").read_text()


def test_unset_roots_leave_src_unconfined(box, monkeypatch):
    root, outside = box
    monkeypatch.setattr(server, "READ_ROOTS", [])
    clip = _video(outside / "free.mp4")
    _call("insert_clip", root, str(clip))
    assert clip.as_uri() in (root / "out.fcpxml").read_text()


def test_edl_source_outside_the_read_roots_is_refused(box):
    root, outside = box
    (outside / "secret.mp4").write_bytes(b"synthetic")
    edl = root / "edl.json"
    edl.write_text(json.dumps({"sources": {"a": str(outside / "secret.mp4")},
                               "ranges": [{"source": "a", "start": 0, "end": 1}]}))
    with pytest.raises(ValueError, match=REFUSED):
        asyncio.run(server.handle_import_edl_json({"filepath": str(edl)}))
    assert not (root / "edl.fcpxml").exists()


def _bundle(root):
    bundle = root / "in.fcpxmld"
    (bundle / "tracking").mkdir(parents=True)
    (bundle / "Info.fcpxml").write_text(PROJECT)
    return bundle


@pytest.fixture
def sent(monkeypatch):
    calls = []
    monkeypatch.setattr(live, "_run_osascript", lambda *a, **k: calls.append(a) or
                        subprocess.CompletedProcess([], 0, "", ""))
    monkeypatch.setattr(live, "fcp_is_running", lambda: False)
    return calls


def _push(bundle, root):
    return live.push_to_fcp(str(bundle), library_location=str(root / "T.fcpbundle"),
                            import_copy_path=str(root / "in_import.fcpxmld"), verify=False)


@pytest.mark.parametrize("name", ["sidecar.bin", "tracking/sidecar.bin", "linked-dir"])
def test_push_refuses_a_sidecar_that_leaves_the_bundle(box, sent, name):
    root, outside = box
    bundle = _bundle(root)
    (outside / "secret.bin").write_bytes(b"synthetic")
    (bundle / name).symlink_to(outside if name == "linked-dir" else outside / "secret.bin")
    with pytest.raises(ValueError, match="outside the source bundle"):
        _push(bundle, root)
    assert not (root / "in_import.fcpxmld").exists() and not sent


def test_push_refuses_a_document_that_leaves_the_bundle(box, sent):
    root, outside = box
    bundle = _bundle(root)
    (outside / "other.fcpxml").write_text(PROJECT)
    (bundle / "Info.fcpxml").unlink()
    (bundle / "Info.fcpxml").symlink_to(outside / "other.fcpxml")
    with pytest.raises(ValueError, match="outside the source bundle"):
        _push(bundle, root)
    assert not (root / "in_import.fcpxmld").exists() and not sent


@pytest.mark.parametrize("name", ["Info.fcpxml", "tracking"])
def test_push_never_writes_through_a_link_planted_in_the_copy(box, sent, name):
    root, outside = box
    bundle = _bundle(root)
    (bundle / "tracking" / "real.bin").write_bytes(b"new")
    copy = root / "in_import.fcpxmld"
    copy.mkdir()
    victim = outside / "victim"
    if name == "tracking":
        victim.mkdir()
    else:
        victim.write_text("untouched")
    (copy / name).symlink_to(victim)
    with pytest.raises(ValueError, match="symlink"):
        _push(bundle, root)
    assert not sent
    assert (list(victim.iterdir()) == []) if name == "tracking" else victim.read_text() == "untouched"


def test_push_keeps_internal_links_and_can_repeat(box, sent):
    root, _ = box
    bundle = _bundle(root)
    (bundle / "tracking" / "real.bin").write_bytes(b"synthetic")
    (bundle / "tracking" / "alias.bin").symlink_to("real.bin")
    for _ in range(2):
        _push(bundle, root)
    copy = root / "in_import.fcpxmld"
    assert (copy / "tracking" / "alias.bin").read_bytes() == b"synthetic"
    assert "library location" in (copy / "Info.fcpxml").read_text() and len(sent) == 2


def test_push_creates_the_missing_parent_of_a_bundle_copy(box, sent):
    root, _ = box
    copy = root / "new" / "staging" / "out.fcpxmld"
    live.push_to_fcp(str(_bundle(root)), library_location=str(root / "T.fcpbundle"),
                     import_copy_path=str(copy), verify=False)
    assert (copy / "Info.fcpxml").is_file() and len(sent) == 1
