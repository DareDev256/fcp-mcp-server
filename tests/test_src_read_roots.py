"""Every operation that takes a media ``src`` confines it to FCP_PROJECTS_DIRS,
and push_to_fcp never copies a bundle member that resolves outside the bundle."""

import asyncio
import json
import os
import shutil
import subprocess
import sys
import textwrap
import wave
from pathlib import Path
from types import SimpleNamespace

import pytest

import server
from fcpxml import audio_sync, live, media_input, scenes, transcribe, watchfolder, writer
from tools import preview, watch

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


def _video(path, *, audio=False, duration=1):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    inputs = ["-f", "lavfi", "-i", "testsrc=size=320x240:rate=30"]
    if audio:
        inputs += ["-f", "lavfi", "-i", "sine=frequency=440"]
    subprocess.run(["ffmpeg", "-v", "error", "-y", *inputs,
                    "-t", str(duration), "-pix_fmt", "yuv420p", str(path)], check=True)
    return path


@pytest.fixture
def box(tmp_path, monkeypatch):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])
    monkeypatch.setattr(server, "LIST_ROOTS", [str(root)])
    monkeypatch.setattr(server, "_SANDBOX_ENABLED", True)
    monkeypatch.setattr(server, "PROJECTS_DIR", str(root))
    # A file:// URL or ~ path checked as a literal relative path would land in here.
    monkeypatch.chdir(root)
    (root / "in.fcpxml").write_text(PROJECT)
    return root, outside


def _preview(action, source):
    return asyncio.run(server.TOOL_HANDLERS[action]({
        "source": str(source), "at": 0, "start": 0, "end": 1, "frames": 2, "cut": 0.5,
    }))


@pytest.mark.parametrize("action", ["preview_frame", "preview_check"])
@pytest.mark.parametrize("spelling", ["absolute", "url", "symlink"])
def test_preview_rejects_an_outside_source_before_probing(box, monkeypatch, action, spelling):
    root, outside = box
    source = outside / "clip.mp4"
    source.touch()
    if spelling == "url":
        source = source.as_uri()
    elif spelling == "symlink":
        link = root / "clip.mp4"
        link.symlink_to(source)
        source = link
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    monkeypatch.setattr(preview.render, "probe_source", lambda *a, **kw: pytest.fail("source reached ffprobe"))
    with pytest.raises(ValueError, match=REFUSED):
        _preview(action, source)


@pytest.mark.parametrize("action", ["preview_frame", "preview_check"])
def test_preview_subprocesses_receive_only_the_validated_file(box, monkeypatch, action):
    root, _ = box
    clip = _video(root / "a clip.mp4", audio=True)
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    run = subprocess.run
    readers = []

    def checked_run(cmd, *args, **kwargs):
        source_probe = cmd[0] == "ffprobe" and "-i" in cmd and "-select_streams" not in cmd
        if source_probe or (cmd[0] == "ffmpeg" and "-ss" in cmd):
            readers.append(cmd)
            assert cmd[cmd.index("-i") + 1] == "fd:"
            assert cmd[cmd.index("-protocol_whitelist") + 1] == "fd"
            assert Path(kwargs["stdin"].name) == clip.resolve()
        return run(cmd, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", checked_run)
    result = _preview(action, clip.as_uri())
    assert any(block.type == "image" for block in result)
    assert {"ffmpeg", "ffprobe"} == {cmd[0] for cmd in readers}
    if action == "preview_check":
        assert "No audio in this source" not in result[0].text
        assert any("s16le" in cmd for cmd in readers)
        assert any("rawvideo" in cmd for cmd in readers)


@pytest.mark.parametrize("action", ["preview_frame", "preview_check"])
@pytest.mark.parametrize("suffix", ["ffconcat", "m3u8"])
def test_preview_restricts_media_manifests_only_with_roots(box, monkeypatch, action, suffix):
    root, _ = box
    clip = _video(root / "clip.mp4")
    playlist = root / f"edit.{suffix}"
    if suffix == "ffconcat":
        playlist.write_text("ffconcat version 1.0\nfile clip.mp4\n")
    else:
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-c", "copy",
                        "-f", "hls", str(playlist)], check=True)
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    if action == "preview_frame":
        # FFmpeg 6.1 can decode these playlists but may return no frames after
        # an input seek. Use an output seek for this read-roots test.
        monkeypatch.setattr(media_input, "frame_input_args",
                            lambda source, seconds: ["-i", source, "-ss", str(seconds)])

    restricted = _preview(action, playlist)
    assert not any(block.type == "image" for block in restricted)
    monkeypatch.setattr(server, "READ_ROOTS", [])
    unrestricted = _preview(action, playlist)
    assert any(block.type == "image" for block in unrestricted)


@pytest.mark.parametrize("swap", ["file", "parent"])
def test_preview_rejects_a_path_swapped_after_validation(box, monkeypatch, swap):
    root, outside = box
    parent = root / "media"
    parent.mkdir()
    clip = parent / "clip.mp4"
    clip.touch()
    other_clip = outside / clip.name
    other_clip.touch()
    validate = server._validate_media_src

    def validate_then_swap(*args, **kwargs):
        checked = validate(*args, **kwargs)
        if swap == "file":
            clip.unlink()
            clip.symlink_to(other_clip)
        else:
            parent.rename(root / "original")
            parent.symlink_to(outside, target_is_directory=True)
        return checked

    monkeypatch.setattr(server, "_validate_media_src", validate_then_swap)
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    monkeypatch.setattr(preview.render, "probe_source", lambda *a, **kw: pytest.fail("swapped input reached FFmpeg"))
    result = _preview("preview_frame", clip)
    assert result[0].type == "text"
    expected = "regular media file" if swap == "file" else "outside the allowed folders"
    assert expected in result[0].text


@pytest.mark.parametrize(("suffix", "encoding", "source", "action"), [
    ("dv", ["-c:v", "dvvideo", "-pix_fmt", "yuv420p"], "testsrc2=s=720x576:r=25", "preview_frame"),
    ("wmv", ["-c:v", "wmv2"], "testsrc2=s=160x120:r=25", "preview_frame"),
    ("h264", ["-c:v", "libx264"], "testsrc2=s=160x120:r=25", "preview_frame"),
    ("hevc", ["-c:v", "libx265", "-x265-params", "pools=1"], "testsrc2=s=160x120:r=25", "preview_frame"),
    ("w64", ["-c:a", "pcm_s16le"], "sine=frequency=440", "preview_check"),
])
def test_preview_accepts_self_contained_formats_with_roots(box, monkeypatch, suffix, encoding, source, action):
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")
    root, _ = box
    clip = root / f"clip.{suffix}"
    subprocess.run(["ffmpeg", "-v", "error", "-f", "lavfi", "-i", source,
                    "-t", "1", *encoding, str(clip)], check=True, capture_output=True)
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    result = _preview(action, clip)
    assert any(block.type == "image" for block in result), result[0].text
    if suffix == "w64":
        assert "No audio in this source" not in result[0].text


@pytest.mark.parametrize("role", ["camera", "mic", "edl", "insert", "project"])
@pytest.mark.parametrize("suffix", ["m3u8", "mp4"])
def test_external_media_readers_give_ffmpeg_only_a_confined_input(box, monkeypatch, role, suffix):
    root, _ = box
    source = root / f"playlist.{suffix}"
    source.write_text("#EXTM3U\n#EXT-X-ENDLIST\n")
    camera = root / "camera.mp4"
    camera.touch()
    readers = []

    def check_read(cmd, *args, **kwargs):
        assert cmd[0] in {"ffprobe", "ffmpeg"}
        assert cmd[cmd.index("-i") + 1] == "fd:"
        assert cmd[cmd.index("-protocol_whitelist") + 1] == "fd"
        formats = set(cmd[cmd.index("-format_whitelist") + 1].split(","))
        assert formats.isdisjoint({"hls", "concat", "dash", "imf", "image2"})
        assert str(source) not in cmd
        path = Path(kwargs["stdin"].name)
        readers.append(path)
        if path == camera:
            facts = {"streams": [{"codec_type": "video", "r_frame_rate": "25/1"},
                                 {"codec_type": "audio"}], "format": {"duration": "2"}}
            return subprocess.CompletedProcess(cmd, 0, json.dumps(facts), "")
        return subprocess.CompletedProcess(cmd, 1, "", "")

    monkeypatch.setattr(shutil, "which", lambda name: name)
    monkeypatch.setattr(subprocess, "run", check_read)
    monkeypatch.setattr(media_input, "_require_fd", lambda binary: None)
    if role in {"camera", "mic"}:
        action = "multicam_interview"
        args = {"cameras": [{"path": str(source if role == "camera" else camera)}]}
        if role == "mic":
            args["mics"] = [{"path": str(source), "speaker": "Speaker"}]
        with pytest.raises(ValueError, match="ffprobe could not read it"):
            asyncio.run(server.TOOL_HANDLERS[action](args))
    elif role == "edl":
        edl = root / "edl.json"
        edl.write_text(json.dumps({"sources": {"a": str(source)},
                                   "ranges": [{"source": "a", "start": 0, "end": 1}]}))
        result = asyncio.run(server.handle_import_edl_json({"filepath": str(edl)}))
        assert "ffprobe could not read it" in result[0].text
    elif role == "insert":
        with pytest.raises(ValueError, match="no picture ffprobe could read"):
            _call("insert_clip", root, str(source))
    else:
        project = root / "in.fcpxml"
        project.write_text(PROJECT.replace("file:///synthetic.mov", source.as_uri()))
        monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
        asyncio.run(server.TOOL_HANDLERS["preview_render"]({"filepath": str(project)}))
    assert source in readers


def test_project_discovery_uses_read_roots_for_an_outside_default(box, monkeypatch):
    root, outside = box
    second = root.parent / "second"
    second.mkdir()
    (second / "second.fcpxml").write_text(PROJECT)
    (outside / "outside.fcpxml").write_text(PROJECT)
    (root / "alias.fcpxml").symlink_to(outside / "outside.fcpxml")
    monkeypatch.setenv("FCP_PROJECTS_DIR", str(outside))
    monkeypatch.setenv("FCP_PROJECTS_DIRS", os.pathsep.join(map(str, (root, second))))
    monkeypatch.setattr(server, "PROJECTS_DIR", os.environ["FCP_PROJECTS_DIR"])
    monkeypatch.setattr(server, "READ_ROOTS", server._read_roots_from_env(os.environ))
    monkeypatch.setattr(server, "LIST_ROOTS", server._list_roots_from_env(os.environ))

    resources = asyncio.run(server.list_resources())
    xml_names = {item.name for item in resources if str(item.uri).startswith("file://")}
    assert xml_names == {"in", "second"}

    monkeypatch.setattr(server, "READ_ROOTS", [])
    resources = asyncio.run(server.list_resources())
    assert {item.name for item in resources if str(item.uri).startswith("file://")} == {"outside"}


def test_rooted_project_preview_can_read_video_audio_and_stills(box, monkeypatch):
    root, cache = box
    clip = _video(root / "clip.mp4", audio=True)
    still = root / "still.png"
    subprocess.run(["ffmpeg", "-v", "error", "-i", str(clip), "-frames:v", "1", str(still)], check=True)
    project = root / "in.fcpxml"
    xml = PROJECT.replace("file:///synthetic.mov", clip.as_uri()).replace('hasVideo="1"', 'hasVideo="1" hasAudio="1"')
    xml = xml.replace("</resources>", (
        '<asset id="r3" name="still" start="0s" duration="0s" format="r1" hasVideo="1">'
        f'<media-rep kind="original-media" src="{still.as_uri()}"/></asset></resources>'
    ))
    xml = xml.replace('duration="10s"><spine>', 'duration="2s"><spine>').replace(
        'duration="10s"/>', 'duration="1s"/><asset-clip ref="r3" name="still" offset="1s" start="0s" duration="1s"/>'
    )
    project.write_text(xml)
    monkeypatch.setattr(preview.render, "cache_dir", lambda: cache)

    result = asyncio.run(server.TOOL_HANDLERS["preview_render"]({
        "filepath": str(project), "height": 120, "burn_in": True,
    }))
    assert "Rendered:" in result[0].text
    assert "UNVERIFIED" not in result[0].text
    assert "Burned-in copy" in result[0].text
    assert any(block.type == "image" for block in result)


@pytest.fixture
def media_project(box, monkeypatch):
    root, outside = box
    monkeypatch.setenv("FCP_MCP_INDEX", "off")

    # Confined reads decode through ffmpeg, so a runner without it cannot run these.
    if not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        pytest.skip("ffmpeg/ffprobe not installed")

    def make(kind, *, duration=1):
        if kind == "file":
            source = _video(root / "clip.mp4", audio=True, duration=duration)
        elif kind == "symlink":
            source = root / "clip.mp4"
            source.symlink_to(_video(outside / "clip.mp4", audio=True))
        else:
            source = root / ("playlist.mp4" if kind == "renamed-playlist" else "playlist.m3u8")
            segment = outside / "segment.ts"
            segment.touch()
            source.write_text(f"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\n{segment}\n#EXT-X-ENDLIST\n")
        project = root / "in.fcpxml"
        project.write_text(PROJECT.replace("file:///synthetic.mov", source.as_uri()))
        return source, project

    return make


@pytest.mark.parametrize("action", ["transcribe_media", "transcript_pack"])
@pytest.mark.parametrize("kind", ["file", "playlist", "symlink"])
def test_project_transcription_passes_only_decoded_wav_to_whisper(media_project, monkeypatch, action, kind):
    source, project = media_project(kind)
    inputs = []
    chunk = SimpleNamespace(text="hello", start=0, end=1, words=[
        SimpleNamespace(word="hello", start=0, end=1),
    ])

    def transcribe(path, **kwargs):
        inputs.append(Path(path))
        if server.READ_ROOTS:
            assert Path(path) != source
            with wave.open(path) as audio:
                assert audio.getframerate() == 16000
                assert audio.getnchannels() == 1
                assert audio.getnframes() > 0
        return iter([chunk]), SimpleNamespace(language="en", duration=1)

    monkeypatch.setitem(sys.modules, "faster_whisper", SimpleNamespace(
        WhisperModel=lambda *a, **kw: SimpleNamespace(transcribe=transcribe),
    ))
    args = {"filepath": str(project)}
    reply = asyncio.run(server.TOOL_HANDLERS[action](args))[0].text
    if kind != "file":
        assert not inputs
        assert ("Confined FFmpeg" if kind == "playlist" else REFUSED) in reply
        return
    assert "hello" in reply
    assert len(inputs) == 1 and not inputs[0].exists()
    source.with_name(source.stem + "_transcript.json").unlink()
    monkeypatch.setattr(server, "READ_ROOTS", [])
    asyncio.run(server.TOOL_HANDLERS[action](args))
    assert inputs[-1] == source


@pytest.mark.parametrize("backend", ["content", "adaptive", "auto"])
@pytest.mark.parametrize("kind", ["file", "playlist", "symlink"])
def test_scene_detection_uses_only_confined_ffmpeg(media_project, monkeypatch, backend, kind):
    _, project = media_project(kind)
    legacy = []

    def scenedetect(path, mode, threshold, min_scene_len):
        legacy.append(mode)
        return {"backend": mode, "cuts": []}

    monkeypatch.setattr(scenes, "_scenedetect_backend", scenedetect)
    args = {"filepath": str(project), "backend": backend}
    reply = asyncio.run(server.TOOL_HANDLERS["detect_scenes"](args))[0].text
    assert not legacy
    assert "uses only the confined FFmpeg backend" in reply
    if kind == "file":
        assert "**Backend**: ffmpeg" in reply
        monkeypatch.setattr(server, "READ_ROOTS", [])
        asyncio.run(server.TOOL_HANDLERS["detect_scenes"](args))
        assert legacy == ["content" if backend == "auto" else backend]
    else:
        assert "**Clips analysed**: 0" in reply


@pytest.mark.parametrize("kind", ["file", "renamed-playlist"])
def test_detect_beats_passes_only_decoded_wav_to_librosa(media_project, monkeypatch, kind):
    source, _ = media_project(kind)
    inputs = []

    def load(path, **kwargs):
        inputs.append(Path(path))
        if server.READ_ROOTS:
            assert Path(path) != source
            with wave.open(path) as audio:
                assert audio.getnframes() > 0
        return [], 44100

    monkeypatch.setitem(sys.modules, "librosa", SimpleNamespace(
        load=load, beat=SimpleNamespace(beat_track=lambda **kw: (120, [])),
        frames_to_time=lambda *a, **kw: [],
    ))
    args = {"media_path": str(source)}
    reply = asyncio.run(server.TOOL_HANDLERS["detect_beats"](args))[0].text
    if kind != "file":
        assert not inputs
        assert "Beat detection unavailable" in reply
        return
    assert "120" in reply
    assert len(inputs) == 1 and not inputs[0].exists()
    monkeypatch.setattr(server, "READ_ROOTS", [])
    asyncio.run(server.TOOL_HANDLERS["detect_beats"](args))
    assert inputs[-1] == source


def test_project_transcription_refuses_an_outside_sidecar(media_project, monkeypatch):
    source, project = media_project("file")
    target = source.parent.parent / "outside" / "transcript.json"
    target.write_text(json.dumps({"words": [], "text": "OUTSIDE TRANSCRIPT"}))
    source.with_name(source.stem + "_transcript.json").symlink_to(target)
    monkeypatch.setattr(server, "transcribe", lambda *a, **kw: None)
    reply = asyncio.run(server.TOOL_HANDLERS["transcribe_media"]({"filepath": str(project)}))[0].text
    assert "OUTSIDE TRANSCRIPT" not in reply


@pytest.mark.parametrize("kind", ["file", "playlist"])
def test_scribe_upload_receives_only_confined_audio(media_project, monkeypatch, kind):
    source, _ = media_project(kind)
    received = []

    def upload(path, language):
        received.append(path)
        assert path != source
        with wave.open(str(path)) as audio:
            assert audio.getnframes() > 0
        return {"text": "hello"}

    monkeypatch.setenv(transcribe.SCRIBE_KEY_ENV, "test-key")
    monkeypatch.setattr(transcribe, "_transcribe_scribe", upload)
    result = transcribe.transcribe(str(source), backend="elevenlabs")
    if kind == "file":
        assert result == {"text": "hello"}
        assert len(received) == 1 and not received[0].exists()
    else:
        assert result is None
        assert not received


@pytest.mark.parametrize("spelling", ["symlink", "absolute"])
def test_preview_render_reports_source_outside_allowed_folders(media_project, monkeypatch, spelling):
    source, project = media_project("symlink")
    if spelling == "absolute":
        project.write_text(project.read_text().replace(source.as_uri(), source.resolve().as_uri()))
    monkeypatch.setattr(preview.render, "cache_dir", lambda: source.parent)
    reply = asyncio.run(server.TOOL_HANDLERS["preview_render"]({"filepath": str(project)}))
    assert "Preview not rendered" in reply[0].text
    assert "outside the allowed folders" in reply[0].text
    assert all(block.type != "resource_link" for block in reply)


def test_multicam_audio_sync_refuses_a_source_swapped_after_probing(media_project, monkeypatch):
    from fcpxml import multicam

    source, _ = media_project("file")
    outside = source.parent.parent / "outside" / "clip.mp4"
    probe = multicam.probe

    def swap_after_probe(path):
        facts = probe(path)
        source.rename(outside)
        source.symlink_to(outside)
        return facts

    monkeypatch.setattr(multicam, "probe", swap_after_probe)
    with pytest.raises(multicam.MulticamError, match="outside the allowed folders"):
        asyncio.run(server.TOOL_HANDLERS["multicam_interview"]({"cameras": [str(source)]}))
    with pytest.raises(audio_sync.SyncError, match="outside the allowed folders"):
        audio_sync.decode(str(source), channel=1)


def test_audio_metadata_wav_fallback_cannot_read_an_outside_source(box, monkeypatch):
    root, outside = box
    target = outside / "audio.wav"
    with wave.open(str(target), "wb") as audio:
        audio.setparams((1, 2, 8000, 0, "NONE", ""))
        audio.writeframes(bytes(16000))
    source = root / "audio.wav"
    source.symlink_to(target)
    assert writer._probe_audio_info(str(source)) is None
    monkeypatch.setattr(server, "READ_ROOTS", [])
    monkeypatch.setattr(subprocess, "run", lambda *a, **kw: subprocess.CompletedProcess([], 1))
    assert writer._probe_audio_info(str(source))["duration"] == 1


@pytest.mark.parametrize("binary", ["ffmpeg", "ffprobe"])
def test_confined_media_requires_ffmpeg_6_1(box, monkeypatch, binary):
    root, _ = box
    source = _video(root / "clip.mp4")
    old = root / binary
    # Report an older version even if the older build advertises fd support.
    old.write_text('#!/bin/sh\nprintf "  fd\\n"\nprintf "%s version 6.0.1\\n" "${0##*/}" >&2\n')
    old.chmod(0o700)
    monkeypatch.setenv("PATH", str(root) + os.pathsep + os.environ["PATH"])
    monkeypatch.setattr(preview.render, "cache_dir", lambda: root)
    reply = _preview("preview_frame", source)
    assert "FFmpeg 6.1 or newer" in reply[0].text
    assert f"Upgrade {binary}" in reply[0].text


@pytest.mark.parametrize(("distinct_seeks", "hard_limit", "works"), [
    (False, True, True), (True, False, True), (True, True, False),
])
def test_preview_render_150_clips_with_low_open_file_limit(media_project, distinct_seeks, hard_limit, works):
    _, project = media_project("file", duration=7)
    original_clip = '<asset-clip ref="r2" name="a" offset="0s" start="0s" duration="10s"/>'
    clips = "".join(
        f'<asset-clip ref="r2" name="a" offset="{i}/6s" start="{i if distinct_seeks else 0}/24s" duration="1/6s"/>'
        for i in range(150)
    )
    project.write_text(project.read_text().replace('frameDuration="1/30s"', 'frameDuration="1/24s"').replace(
        original_clip, clips,
    ).replace(
        'duration="10s"><spine>', 'duration="25s"><spine>',
    ))
    script = textwrap.dedent("""
        import asyncio
        import resource
        import sys
        from pathlib import Path

        import server
        from tools import preview

        project, rooted, hard_limit = sys.argv[1:]
        root = Path(project).parent
        server.READ_ROOTS = [str(root)] if rooted == "True" else []
        preview.render.cache_dir = lambda: root
        preview._open_beside_terminal = lambda paths: None
        graph_to_args = preview.render.graph_to_args

        def limit_ffmpeg_threads(*args, **kwargs):
            command = graph_to_args(*args, **kwargs)
            # Keep the stress on descriptors, including on FFmpeg 6.1 builds
            # that start several decoder threads per input by default.
            return [command[0], "-cpucount", "1", *command[1:]]

        preview.render.graph_to_args = limit_ffmpeg_threads
        _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        resource.setrlimit(resource.RLIMIT_NOFILE, (256, 256 if hard_limit == "True" else hard))
        reply = asyncio.run(server.call_tool("preview_render", {"filepath": project, "height": 64}))
        print(reply[0].text)
        assert resource.getrlimit(resource.RLIMIT_NOFILE)[0] == 256
    """)

    def render(rooted):
        result = subprocess.run(
            [sys.executable, "-c", script, str(project), str(rooted), str(hard_limit)],
            cwd=Path(__file__).resolve().parents[1], capture_output=True, text=True, check=True, timeout=120,
        )
        return result.stdout

    baseline = render(False)
    assert "Rendered:" in baseline, baseline
    reply = render(True)
    if works:
        assert "Rendered:" in reply, reply
        baseline_duration = next(line for line in baseline.splitlines() if line.startswith("Duration "))
        assert baseline_duration in reply
        assert "against an expected 25.000s" in reply
        assert "UNVERIFIED" not in reply
    else:
        assert "Preview not rendered: Too many open files for confined FFmpeg inputs" in reply


def test_list_projects_falls_back_to_read_roots_for_an_outside_default(box, monkeypatch):
    root, outside = box
    second = root.parent / "second"
    second.mkdir()
    (second / "second.fcpxml").write_text(PROJECT)
    (outside / "outside.fcpxml").write_text(PROJECT)
    monkeypatch.setattr(server, "PROJECTS_DIR", str(outside))
    monkeypatch.setattr(server, "READ_ROOTS", [str(root), str(second)])

    result = asyncio.run(server.handle_list_projects({}))
    assert "in.fcpxml" in result[0].text
    assert "second.fcpxml" in result[0].text
    assert "outside.fcpxml" not in result[0].text
    with pytest.raises(ValueError, match="escapes allowed root"):
        asyncio.run(server.handle_list_projects({"directory": str(outside)}))

    monkeypatch.setattr(server, "READ_ROOTS", [])
    monkeypatch.setattr(server, "LIST_ROOTS", [str(outside)])
    assert "outside.fcpxml" in asyncio.run(server.handle_list_projects({}))[0].text


@pytest.mark.parametrize("spelling", ["argument", "default", "symlink"])
def test_watch_start_checks_its_directory_before_baselining(box, monkeypatch, spelling):
    root, outside = box
    monkeypatch.setattr(watch, "_STATE", {})
    if spelling == "default":
        monkeypatch.setenv("FCP_WATCH_DIR", str(outside))
        args = {}
    elif spelling == "symlink":
        link = root / "exports"
        link.symlink_to(outside, target_is_directory=True)
        args = {"directory": str(link)}
    else:
        args = {"directory": str(outside)}
    monkeypatch.setattr(watch.Watcher, "baseline", lambda self: pytest.fail("directory reached watcher"))
    result = asyncio.run(watch.handle_watch_start(args))
    assert "escapes allowed root" in result[0].text
    assert not watch._STATE


def test_watch_baselines_only_exports_and_sidecars_in_the_roots(box, monkeypatch):
    root, outside = box
    monkeypatch.setattr(watch, "_STATE", {})
    bundle = root / "project.fcpxmld"
    bundle.mkdir()
    (bundle / "Info.fcpxml").write_text(PROJECT)
    other_project = outside / "project.fcpxml"
    other_project.write_text(PROJECT)
    (root / "link.fcpxml").symlink_to(other_project)
    (bundle / "sidecar").symlink_to(other_project)
    digested = []
    monkeypatch.setattr(watchfolder, "_digest_file", lambda path, digest: digested.append(path.resolve()))

    result = asyncio.run(watch.handle_watch_start({"directory": str(root)}))
    assert "Watching" in result[0].text
    assert set(digested) == {(root / "in.fcpxml").resolve(), (bundle / "Info.fcpxml").resolve()}


@pytest.mark.parametrize(("action", "field", "name"), [
    ("detect_beats", "media_path", "audio.wav"),
    ("set_custom_lut", "lut_path", "look.cube"),
    ("insert_clip", "src", "clip.mp4"),
])
def test_direct_media_arguments_check_the_symlink_target(box, action, field, name):
    root, outside = box
    target = outside / name
    target.write_text("LUT_3D_SIZE 2")
    link = root / name
    link.symlink_to(target)
    args = {
        "filepath": str(root / "in.fcpxml"), "output_path": str(root / "out.fcpxml"),
        "position": "end", "clip_paths": ["/fcpxml[1]/library[1]"], field: str(link),
    }
    with pytest.raises(ValueError, match=REFUSED):
        asyncio.run(server.TOOL_HANDLERS[action](args))


def test_relink_checks_the_generated_target_before_probing_its_existence(box):
    root, outside = box
    with pytest.raises(ValueError, match=REFUSED):
        asyncio.run(server.TOOL_HANDLERS["relink_media"]({
            "filepath": str(root / "in.fcpxml"), "find": "/synthetic.mov",
            "replace": str(outside / "replacement.mov"), "dry_run": True,
        }))


def test_push_checks_the_named_library_before_handing_it_to_final_cut(box, monkeypatch):
    root, outside = box
    monkeypatch.setattr(live, "push_to_fcp", lambda *a, **kw: pytest.fail("unchecked library reached Final Cut"))
    with pytest.raises(ValueError, match=REFUSED):
        asyncio.run(server.handle_push_to_fcp({
            "filepath": str(root / "in.fcpxml"),
            "library_location": str(outside / "New Library.fcpbundle"),
        }))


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


def test_a_transcript_cache_that_links_outside_is_not_read(tmp_path, monkeypatch):
    from tools import find, organize

    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    media = root / "a.mp4"
    media.write_bytes(b"")
    (outside / "s.json").write_text('{"text": "secret", "words": []}')
    (root / "a_transcript.json").symlink_to(outside / "s.json")
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])
    monkeypatch.setattr(find._index.Index, "open", classmethod(lambda cls: None))

    assert find._transcript_for(str(media)) is None
    assert organize._derivable_text(str(media)) == ("", "")

    monkeypatch.setattr(server, "READ_ROOTS", [])
    assert find._transcript_for(str(media))["text"] == "secret"
    assert organize._derivable_text(str(media))[1] == "secret"


@pytest.mark.parametrize("name", ["t.txt", "s.srt", "b.json"])
def test_a_text_input_that_links_outside_is_refused(tmp_path, monkeypatch, name):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / name).write_text("0:00 secret")
    (root / name).symlink_to(outside / name)
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])

    with pytest.raises(ValueError, match="escapes the allowed roots"):
        server._resolve_read_path(str(root / name), "Text file")
    source = Path(server.__file__).read_text()
    for argument in ('arguments["beats_path"]', 'arguments["srt_path"]', "transcript_path"):
        assert f"_resolve_read_path({argument}" in source


def test_a_bundle_whose_info_links_outside_is_refused(tmp_path, monkeypatch):
    root, outside = tmp_path / "root", tmp_path / "outside"
    bundle = root / "x.fcpxmld"
    bundle.mkdir(parents=True)
    outside.mkdir()
    (outside / "secret.fcpxml").write_text("<fcpxml/>")
    (bundle / "Info.fcpxml").symlink_to(outside / "secret.fcpxml")
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])

    with pytest.raises(ValueError, match="leads outside it"):
        server._validate_filepath(str(bundle), (".fcpxml", ".fcpxmld"))
    monkeypatch.setattr(server, "READ_ROOTS", [])
    assert server._validate_filepath(str(bundle), (".fcpxml", ".fcpxmld"))


def test_expected_sha256_does_not_hash_a_file_outside_the_roots(tmp_path, monkeypatch):
    root, outside = tmp_path / "root", tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    secret = outside / "secret.wav"
    secret.write_bytes(b"secret")
    (root / "link.wav").symlink_to(secret)
    (root / "link.fcpxml").symlink_to(secret)
    monkeypatch.setattr(server, "READ_ROOTS", [str(root)])

    digest = server._journal.file_hash(str(secret))
    for path in (secret, root / "link.wav", root / "link.fcpxml"):
        reply = server._project_guard({"filepath": str(path), "expected_sha256": "0" * 64})
        assert reply[0].text.startswith("Refused") and digest not in reply[0].text

    monkeypatch.setattr(server, "READ_ROOTS", [])
    reply = server._project_guard({"filepath": str(secret), "expected_sha256": "0" * 64})
    assert digest in reply[0].text


def test_a_bundle_sidecar_that_links_outside_is_not_hashed(tmp_path, monkeypatch):
    from fcpxml import changes

    bundle, outside = tmp_path / "root" / "p.fcpxmld", tmp_path / "outside"
    bundle.mkdir(parents=True)
    outside.mkdir()
    (outside / "secret").write_bytes(b"secret")
    (bundle / "side").symlink_to(outside / "secret")
    monkeypatch.setattr(server, "READ_ROOTS", [str(tmp_path / "root")])

    with pytest.raises(ValueError, match="outside the source bundle"):
        changes._Cut._read_sidecars(bundle)
