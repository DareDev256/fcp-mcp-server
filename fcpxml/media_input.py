"""Constrain FFmpeg readers to opened local files when the server has read roots."""

import errno
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from collections.abc import Callable, Sequence
from contextlib import ExitStack, contextmanager
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import BinaryIO

# Only self-contained formats here. In particular, omit playlist demuxers and
# image2, whose inputs can name a sequence of files. Still images use the
# byte-probed *_pipe demuxers with the same seekable descriptor as video.
_SINGLE_FILE_FORMATS = ",".join((
    "mov", "matroska", "webm", "avi", "mxf", "mpeg", "mpegts", "flv", "ogg",
    "dv", "asf", "h264", "hevc", "wav", "w64", "aiff", "mp3", "aac", "flac", "caf", "ac3", "eac3",
    "png_pipe", "jpeg_pipe", "tiff_pipe", "bmp_pipe", "webp_pipe", "gif", "apng", "dpx_pipe",
))

_read_roots: Callable[[], Sequence[str]] = tuple


class OutsideReadRootsError(PermissionError):
    """The file opened by the reader is outside the configured roots."""


class MediaToolError(RuntimeError):
    """A media tool cannot run in confined mode."""


def bind_read_roots(read_roots: Callable[[], Sequence[str]]) -> None:
    """Use the live server configuration without importing the server."""
    global _read_roots
    _read_roots = read_roots


def read_roots() -> Sequence[str]:
    return _read_roots()


def frame_input_args(source: str, seconds: float) -> list[str]:
    seek = ["-ss", str(seconds)]
    source_args = ["-i", str(source)]
    # Elementary streams lack a container's seek table. Decode up to the frame
    # for these extensions. The demuxer is still selected from the input bytes.
    if read_roots() and Path(source).suffix.lower() in {".h264", ".hevc"}:
        return source_args + seek
    return seek + source_args


def still_loop_args() -> list[str]:
    # The single-picture pipe demuxers don't implement image2's -loop option.
    return ["-stream_loop", "-1"] if read_roots() else ["-loop", "1"]


def _descriptor_path(fd: int) -> Path:
    if sys.platform == "darwin":
        import fcntl

        # Darwin's F_GETPATH requires a MAXPATHLEN-byte buffer. Some Python
        # versions do not export the command constant (50 in Darwin's fcntl.h).
        raw = fcntl.fcntl(fd, getattr(fcntl, "F_GETPATH", 50), bytes(1024))
        return Path(os.fsdecode(raw.split(b"\0", 1)[0]))
    if sys.platform == "linux":
        return Path(os.readlink(f"/proc/self/fd/{fd}"))
    raise OSError("Cannot verify media file descriptors on this platform")


def open_input(source: str, roots: Sequence[str]) -> BinaryIO:
    """Open one regular file and verify the kernel's path for the opened fd."""
    def checked_open(path: str, flags: int) -> int:
        try:
            fd = os.open(path, flags | os.O_NOFOLLOW | os.O_NONBLOCK)
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                raise OSError(f"Not a regular media file: {source}") from exc
            raise
        try:
            opened = os.fstat(fd)
            if not stat.S_ISREG(opened.st_mode):
                raise OSError(f"Not a regular media file: {source}")
            actual = _descriptor_path(fd)
            if not actual.is_absolute():
                raise OSError(f"Cannot verify the opened media file: {source}")
            if roots and not _inside_roots(actual, roots):
                raise OutsideReadRootsError(f"Source is outside the allowed folders: {source}")
            if not os.path.samestat(opened, actual.lstat()):
                raise OSError(f"Cannot verify the opened media file: {source}")
        except BaseException:
            os.close(fd)
            raise
        return fd

    return open(source, "rb", buffering=0, opener=checked_open)


def _inside_roots(actual: Path, roots: Sequence[str]) -> bool:
    for root in map(Path, roots):
        try:
            # Roots were resolved at configuration time. A replacement symlink
            # does not get to redefine a configured root.
            if root.resolve() != root:
                continue
            root_stat = root.lstat()
            if not stat.S_ISDIR(root_stat.st_mode):
                continue
            if actual.is_relative_to(root):
                return True
            # F_GETPATH can return different casing on a case-insensitive volume.
            prefix = Path(*actual.parts[:len(root.parts)])
            if (sys.platform == "darwin" and str(prefix).casefold() == str(root).casefold()
                    and os.path.samestat(prefix.lstat(), root_stat)):
                return True
        except (OSError, RuntimeError):
            continue
    return False


@lru_cache(maxsize=8)
def _supports_fd(executable: str, _identity: tuple[int, int, int]) -> bool:
    # -protocols prints the build banner on stderr and the protocol list on stdout.
    info = subprocess.run([executable, "-protocols"], capture_output=True, text=True, timeout=10)
    version = re.search(r"\bversion n?(\d+)\.(\d+)", info.stderr)
    return (info.returncode == 0 and version is not None
            and tuple(map(int, version.groups())) >= (6, 1)
            and "fd" in info.stdout.split())


def _require_fd(executable: str) -> None:
    binary = shutil.which(executable)
    if binary is None:
        raise MediaToolError(f"{executable} is required for confined media reads.")
    try:
        binary_stat = os.stat(binary)
        supported = _supports_fd(binary, (binary_stat.st_dev, binary_stat.st_ino, binary_stat.st_mtime_ns))
    except (OSError, subprocess.TimeoutExpired):
        supported = False
    if not supported:
        raise MediaToolError(
            f"FCP_PROJECTS_DIRS requires FFmpeg 6.1 or newer with the fd protocol "
            f"enabled. Upgrade {executable} on PATH."
        )


@contextmanager
def command(args: list, *, media_file: BinaryIO | None = None, generated: bool = False, **kwargs):
    """Prepare a media reader with one descriptor per local input in confined mode.

    Callers supply ffmpeg's -i arguments or ffprobe's final positional input.
    Use this for paths from tool arguments and projects. Generated artifacts may
    live in the server's cache, which is outside the project roots.
    """
    roots = read_roots()
    if not roots and media_file is None:
        yield args, kwargs
        return

    has_stdin_pipe = kwargs.get("stdin") == subprocess.PIPE
    positions = [
        index + 1 for index, value in enumerate(args)
        if value == "-i" and not (has_stdin_pipe and args[index + 1] == "pipe:0")
    ]
    if args[0] == "ffprobe" and not positions:
        positions = [len(args) - 1]
    with ExitStack() as stack:
        files = [media_file] if media_file is not None else [
            stack.enter_context(open_input(os.path.realpath(args[index]), () if generated else roots))
            for index in positions
        ]
        if files:
            _require_fd(args[0])
        # stdin preserves the usual single-input interface. For a graph each
        # input needs its own file position, even when a path occurs twice.
        use_stdin = len(files) == 1 and not has_stdin_pipe
        if use_stdin:
            kwargs["stdin"] = files[0]
        else:
            kwargs["pass_fds"] = tuple(file.fileno() for file in files)
        checked = list(args)
        for index, file in reversed(list(zip(positions, files, strict=True))):
            file.seek(0)
            options = ["-protocol_whitelist", "fd", "-format_whitelist", _SINGLE_FILE_FORMATS]
            if not use_stdin:
                options += ["-fd", str(file.fileno())]
            input_start = index - 1 if args[index - 1] == "-i" else index
            checked[input_start:index + 1] = [*options, "-i", "fd:"]
        yield checked, kwargs


def run(args: list, **kwargs):
    roots = read_roots()
    if roots and args[0] == "ffmpeg" and kwargs.get("media_file") is None:
        import resource

        # FFmpeg dup()s every fd: input. Separate seeks must keep independent
        # file positions, so budget both each inherited fd and its duplicate.
        count = args.count("-i")
        needed = 2 * count + 32
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if count > 1 and soft != resource.RLIM_INFINITY and soft < needed:
            limit = needed if hard == resource.RLIM_INFINITY else min(hard, needed)
            generated = kwargs.pop("generated", False)
            launcher = [
                sys.executable, "-c", "from fcpxml.media_input import _exec_media; _exec_media()",
                str(limit), json.dumps(list(roots)), "1" if generated else "0",
                *args,
            ]
            kwargs.pop("media_file", None)
            return subprocess.run(launcher, **kwargs)
    try:
        with command(args, **kwargs) as (checked, options):
            return subprocess.run(checked, **options)
    except OSError as exc:
        if roots and exc.errno in (errno.EMFILE, errno.ENFILE):
            raise MediaToolError(_FD_LIMIT_MESSAGE) from exc
        raise


_FD_LIMIT_MESSAGE = (
    "Too many open files for confined FFmpeg inputs. Raise the open-file limit (ulimit -n)."
)


def _exec_media() -> None:
    """Open and pass the media fds in a child with its own open-file limit."""
    import resource

    limit, raw_roots, generated, *args = sys.argv[1:]
    roots = json.loads(raw_roots)
    bind_read_roots(lambda: roots)
    try:
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        if int(limit) > soft:
            resource.setrlimit(resource.RLIMIT_NOFILE, (int(limit), hard))
    except (OSError, ValueError) as exc:
        sys.exit(f"Could not raise the open-file limit for confined FFmpeg inputs: {exc}")
    try:
        with command(args, generated=generated == "1") as (checked, options):
            for fd in options["pass_fds"]:
                os.set_inheritable(fd, True)
            os.execvp(checked[0], checked)
    except (OSError, ValueError, MediaToolError) as exc:
        sys.exit(_FD_LIMIT_MESSAGE if getattr(exc, "errno", None) in (errno.EMFILE, errno.ENFILE) else str(exc))


@contextmanager
def decoded_wav(source: str, *, seconds: float | None = None, speech: bool = False):
    """Give an audio library a private, self-contained WAV in confined mode."""
    if not read_roots():
        yield source
        return
    with tempfile.TemporaryDirectory(prefix="fcp-media-") as directory:
        path = str(Path(directory) / "audio.wav")
        args = ["ffmpeg", "-hide_banner", "-nostdin", "-v", "error",
                "-i", source, "-map", "0:a:0", "-vn"]
        if seconds is not None:
            args += ["-t", str(seconds)]
        if speech:
            args += ["-ac", "1", "-ar", "16000"]
        try:
            result = run([*args, "-c:a", "pcm_s16le", "-f", "wav", path],
                         capture_output=True, text=True, timeout=600)
        except subprocess.TimeoutExpired as exc:
            raise OSError(f"Confined FFmpeg timed out decoding audio from {source}") from exc
        if result.returncode:
            detail = " / ".join((result.stderr or "").strip().splitlines()[-3:])
            raise OSError(f"Confined FFmpeg could not decode audio from {source}: {detail}")
        yield path


def probe_video(path: str) -> dict | None:
    """Read a video's authoring metadata without handing FFprobe its path."""
    if not read_roots():
        from .gen import probe_media

        return probe_media(path)
    if shutil.which("ffprobe") is None:
        return None
    try:
        result = run(
            ["ffprobe", "-v", "error", "-of", "json", "-show_streams", "-show_format", path],
            capture_output=True, text=True, timeout=60,
        )
        if result.returncode != 0:
            return None
        info = json.loads(result.stdout)
        streams = info.get("streams", [])
        video = next((stream for stream in streams if stream.get("codec_type") == "video"), None)
        if video is None:
            return None
        fps = Fraction(video.get("r_frame_rate") or video.get("avg_frame_rate") or "")
        duration = Fraction(str(info.get("format", {}).get("duration") or video.get("duration") or ""))
        if fps <= 0 or duration <= 0:
            return None
        return {
            "fps": fps, "duration": duration.limit_denominator(100000),
            "width": int(video.get("width") or 0), "height": int(video.get("height") or 0),
            "has_audio": any(stream.get("codec_type") == "audio" for stream in streams),
        }
    except (OSError, subprocess.TimeoutExpired, ValueError, ZeroDivisionError):
        return None
