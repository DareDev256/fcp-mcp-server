"""Why a local transcription failed, said instead of guessed.

faster-whisper 1.2.1 calls av.open(metadata_errors=...), which PyAV 19
removed, so on a fresh install every clip came back "untranscribable
(faster-whisper not installed or media unreadable)" with the install hint,
although faster-whisper WAS installed. These tests fake faster_whisper (no
model download) and check that the real error reaches the reply, that the
install hint appears only when the package is really missing, and that the
[transcribe] extra keeps PyAV below 19.
"""

import builtins
import re
import sys
import types
from pathlib import Path

import pytest

from fcpxml import transcribe as tr
from tests.test_transcribe import PROJECT_XML

PYAV_19_ERROR = "open() got an unexpected keyword argument 'metadata_errors'"


def _fake_whisper(monkeypatch, *, fail_with=None):
    """Install a stand-in faster_whisper whose model raises *fail_with* or
    returns one segment with two words."""

    class Model:
        def __init__(self, *args, **kwargs):
            pass

        def transcribe(self, path, **kwargs):
            if fail_with is not None:
                raise fail_with
            word = types.SimpleNamespace
            seg = types.SimpleNamespace(
                text=" hello there", start=0.0, end=1.0,
                words=[word(word=" hello", start=0.0, end=0.4), word(word=" there", start=0.5, end=1.0)],
            )
            return iter([seg]), types.SimpleNamespace(language="en", duration=1.0)

    monkeypatch.setitem(sys.modules, "faster_whisper", types.SimpleNamespace(WhisperModel=Model))


def _block_whisper_import(monkeypatch):
    real_import = builtins.__import__

    def block(name, *args, **kwargs):
        if name.startswith("faster_whisper"):
            raise ImportError("blocked for test")
        return real_import(name, *args, **kwargs)

    monkeypatch.delitem(sys.modules, "faster_whisper", raising=False)
    monkeypatch.setattr(builtins, "__import__", block)


@pytest.fixture
def wav(tmp_path):
    f = tmp_path / "raw.wav"
    f.write_bytes(b"RIFF0000WAVE")
    return f


class TestFailureReason:
    def test_missing_package_says_not_installed(self, wav, monkeypatch):
        _block_whisper_import(monkeypatch)
        assert tr.transcribe(str(wav)) is None
        assert tr.failure_reason(str(wav)) == tr.NOT_INSTALLED

    def test_decode_failure_names_the_exception(self, wav, monkeypatch):
        _fake_whisper(monkeypatch, fail_with=TypeError(PYAV_19_ERROR))
        assert tr.transcribe(str(wav)) is None
        reason = tr.failure_reason(str(wav))
        assert reason.startswith("faster-whisper failed: TypeError: ")
        assert "metadata_errors" in reason
        assert "not installed" not in reason

    def test_long_error_is_one_bounded_line(self, wav, monkeypatch):
        _fake_whisper(monkeypatch, fail_with=RuntimeError("line one\nline two " + "x" * 1000))
        assert tr.transcribe(str(wav)) is None
        reason = tr.failure_reason(str(wav))
        assert "\n" not in reason
        assert len(reason) <= tr._FAILURE_MAX_CHARS
        assert reason.endswith("…")

    def test_success_clears_an_earlier_failure(self, wav, monkeypatch):
        _fake_whisper(monkeypatch, fail_with=TypeError(PYAV_19_ERROR))
        assert tr.transcribe(str(wav)) is None
        _fake_whisper(monkeypatch)
        result = tr.transcribe(str(wav))
        assert result is not None and [w["word"] for w in result["words"]] == ["hello", "there"]
        assert tr.failure_reason(str(wav)) is None

    def test_never_tried_is_none(self, tmp_path):
        assert tr.failure_reason(str(tmp_path / "never.wav")) is None


class TestTranscribeMediaReply:
    def _project(self, tmp_path, wav):
        fcpxml_path = tmp_path / "project.fcpxml"
        fcpxml_path.write_text(PROJECT_XML.format(src=f"file://{wav}"))
        return str(fcpxml_path)

    async def test_decode_failure_reaches_the_reply_without_install_hint(self, tmp_path, wav, monkeypatch):
        from server import handle_transcribe_media

        _fake_whisper(monkeypatch, fail_with=TypeError(PYAV_19_ERROR))
        text = (await handle_transcribe_media({"filepath": self._project(tmp_path, wav)}))[0].text
        assert "faster-whisper failed: TypeError" in text
        assert "metadata_errors" in text
        assert "Install the optional transcription extra" not in text

    async def test_missing_package_still_gets_install_hint(self, tmp_path, wav, monkeypatch):
        from server import handle_transcribe_media

        _block_whisper_import(monkeypatch)
        text = (await handle_transcribe_media({"filepath": self._project(tmp_path, wav)}))[0].text
        assert tr.NOT_INSTALLED in text
        assert "Install the optional transcription extra" in text

    async def test_filler_removal_reports_the_real_error(self, tmp_path, wav, monkeypatch):
        from server import handle_remove_filler_words

        _fake_whisper(monkeypatch, fail_with=TypeError(PYAV_19_ERROR))
        text = (await handle_remove_filler_words({"filepath": self._project(tmp_path, wav)}))[0].text
        assert "metadata_errors" in text
        assert "Install the optional transcription extra" not in text


def test_transcribe_extra_keeps_pyav_below_19():
    pyproject = (Path(__file__).resolve().parent.parent / "pyproject.toml").read_text()
    block = re.search(r"^transcribe = \[(.*?)^\]", pyproject, re.S | re.M)
    assert block, "no [transcribe] extra in pyproject.toml"
    deps = [line.split("#")[0].strip().strip('",') for line in block.group(1).splitlines()]
    assert "av<19" in deps
