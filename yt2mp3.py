#!/usr/bin/env python3
"""Download one or more YouTube videos as 192 kbps MP3 files into downloads/."""

from __future__ import annotations

import argparse
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional, Tuple

import yt_dlp
from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    SpinnerColumn,
    TaskProgressColumn,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)
from rich.table import Table
from rich.text import Text
from rich.theme import Theme

DEFAULT_OUTPUT_DIR = Path("downloads")
INVALID_FILENAME_CHARS_RE = re.compile(r'[/\\:*?"<>|]')
CONTROL_CHARS_RE = re.compile(r"[\x00-\x1f\x7f]")
WHITESPACE_RE = re.compile(r"\s+")
MAX_FILENAME_STEM_LENGTH = 120
FIRST_RUN_MARKER = Path.home() / ".yt2mp3_seen"

# ---------------------------------------------------------------------------
# Display setup: one console for the whole run.
# ---------------------------------------------------------------------------

THEME = Theme(
    {
        "brand": "bold bright_cyan",
        "accent": "bold bright_magenta",
        "value": "bold white",
        "muted": "grey54",
        "ok": "bold bright_green",
        "warn": "bold yellow",
        "err": "bold bright_red",
        "step": "bold bright_cyan",
        "key": "grey62",
    }
)

console = Console(theme=THEME, highlight=False, soft_wrap=False)


class Glyphs:
    """Emoji when the terminal can show them, plain ASCII when it cannot."""

    def __init__(self, emoji: bool) -> None:
        self.emoji = emoji
        self.note = "♪" if emoji else ">"
        self.ok = "✔" if emoji else "[ok]"
        self.fail = "✖" if emoji else "[x]"
        self.dot = "•" if emoji else "-"
        self.arrow = "→" if emoji else "->"


def _emoji_supported() -> bool:
    """Report whether the terminal encoding can show non-ASCII glyphs."""
    if os.environ.get("NO_EMOJI") or os.environ.get("TERM") == "dumb":
        return False
    encoding = (getattr(sys.stdout, "encoding", "") or "").lower().replace("-", "")
    return encoding.startswith("utf")


GLYPHS = Glyphs(_emoji_supported())


def _narrow() -> bool:
    """True when the terminal is too small for the wide layout."""
    return console.width < 72


def _format_size(num_bytes: int) -> str:
    """Return a short human-readable size such as '4.2 MB'."""
    size = float(max(0, num_bytes))
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} GB"


def _show_header(urls: list[str]) -> None:
    """Print the app header with the mode and output settings."""
    count = len(urls)
    mode = "Single video" if count == 1 else f"Batch {GLYPHS.dot} {count} videos"

    if _narrow():
        console.print(f"[brand]{GLYPHS.note} YT {GLYPHS.arrow} MP3[/]  [muted]{mode}[/]")
        console.print(f"[muted]Saves 192 kbps MP3 to {DEFAULT_OUTPUT_DIR}/[/]")
        return

    info = Table.grid(padding=(0, 2))
    info.add_column(style="key", justify="right")
    info.add_column()
    info.add_row("Mode", f"[value]{mode}[/]")
    info.add_row("Output", f"[value]{DEFAULT_OUTPUT_DIR}/[/] [muted]{GLYPHS.dot} 192 kbps MP3[/]")
    info.add_row("Stop", "[value]Ctrl+C[/]")

    console.print(
        Panel(
            info,
            title=f"[brand]{GLYPHS.note}  YT {GLYPHS.arrow} MP3[/]",
            subtitle="[muted]audio downloader[/]",
            border_style="brand",
            box=box.ROUNDED,
            padding=(0, 2),
            expand=False,
        )
    )


def _show_help_once() -> None:
    """Show a short help panel on the first run, a one-line hint afterwards."""
    lines = [
        "[value]py yt2mp3.py[/] [muted]LINK[/]              one video",
        "[value]py yt2mp3.py[/] [muted]LINK1 LINK2 …[/]     batch",
        "[value]py yt2mp3.py --help[/]             all options",
        "",
        "[muted]Quotes are optional. Stop any time with Ctrl+C.[/]",
    ]
    try:
        seen = FIRST_RUN_MARKER.exists()
        if not seen:
            FIRST_RUN_MARKER.write_text("yes", encoding="utf-8")
    except OSError:
        seen = True

    if seen:
        console.print('[muted]Tip: run "py yt2mp3.py --help" for options.[/]')
        return

    console.print(
        Panel(
            "\n".join(lines),
            title="[accent]Quick start[/]",
            border_style="accent",
            box=box.ROUNDED,
            padding=(0, 2),
            expand=False,
        )
    )


def _show_job(index: int, total: int, url: str) -> None:
    """Announce the video that starts now."""
    label = f"[step]\\[{index}/{total}][/]"
    console.print(f"{label} [value]{url}[/]")


def _make_progress() -> Progress:
    """Build a light progress bar: percent always, size/speed/time when it fits."""
    columns = [
        SpinnerColumn(style="brand"),
        TextColumn("[value]{task.description}"),
        BarColumn(bar_width=None, style="grey30", complete_style="brand", finished_style="ok"),
        TaskProgressColumn(),
    ]
    if console.width >= 64:
        columns.append(DownloadColumn())
    if console.width >= 76:
        columns.append(TransferSpeedColumn())
    if console.width >= 92:
        columns.append(TimeRemainingColumn())
    return Progress(*columns, console=console, transient=True)


def _update_progress(progress: Progress, task_id, data: dict) -> None:
    """Feed one yt-dlp progress event into the bar."""
    status = data.get("status")
    if status == "downloading":
        total = data.get("total_bytes") or data.get("total_bytes_estimate")
        done = data.get("downloaded_bytes") or 0
        progress.update(
            task_id,
            description="Downloading",
            total=total,
            completed=done,
            speed=data.get("speed"),
            time_remaining=data.get("eta"),
        )
    elif status == "finished":
        progress.update(
            task_id,
            description="Converting to MP3",
            total=None,
            speed=None,
            time_remaining=None,
        )
    elif status == "error":
        progress.update(task_id, description="Download failed", speed=None, time_remaining=None)


def _run_download(url: str, **kwargs) -> Tuple[bool, Optional[Path], str]:
    """Run download_mp3() behind the live progress display."""
    with _make_progress() as progress:
        task_id = progress.add_task("Preparing audio", total=None)

        def hook(data: dict) -> None:
            _update_progress(progress, task_id, data)

        result = download_mp3(url=url, progress_hook=hook, **kwargs)
        if result[0]:
            progress.update(task_id, description="Finished", total=100, completed=100)
        elif console.is_terminal:
            progress.update(task_id, description="Failed", speed=None, time_remaining=None)
    return result


def _finish_animation(path: Path, size: int) -> None:
    """Short, light 'done' animation. Nothing at all in a non-colour run."""
    if not console.is_terminal:
        return
    with console.status(f"[ok]{GLYPHS.ok} MP3 ready[/]", spinner="dots") as status:
        for label in ("Writing file", "Checking size"):
            status.update(f"[ok]{label}…[/]")
            time.sleep(0.15)


def _show_saved(path: Path, size: int) -> None:
    """Print one finished file with its path and size."""
    console.print(
        f"[ok]{GLYPHS.ok} Saved[/]  [value]{path}[/]  [muted]{_format_size(size)}[/]"
    )


def _show_error(url: str, reason: str) -> None:
    """Print a short, plain error block for one URL."""
    body = Text()
    body.append("What happened\n", style="key")
    body.append(f"{reason}\n\n", style="value")
    body.append("What to do\n", style="key")
    body.append("See the tip after this box, then try again.", style="muted")
    console.print(
        Panel(
            body,
            title=f"[err]{GLYPHS.fail} Could not download[/]",
            subtitle=f"[muted]{url}[/]",
            border_style="err",
            box=box.ROUNDED,
            padding=(0, 2),
            expand=False,
        )
    )


def _show_summary(saved: list[Tuple[Path, int]], failed: list[Tuple[str, str]]) -> None:
    """Print the final summary: counts, saved paths and sizes, failed URLs."""
    if saved:
        files = Table(
            box=box.SIMPLE_HEAD,
            show_edge=False,
            pad_edge=False,
            expand=False,
            header_style="key",
        )
        files.add_column("#", justify="right", style="muted", no_wrap=True)
        files.add_column("Saved file", style="value", overflow="fold")
        files.add_column("Size", justify="right", style="ok", no_wrap=True)
        for number, (path, size) in enumerate(saved, start=1):
            files.add_row(str(number), str(path), _format_size(size))
    else:
        files = None

    total_bytes = sum(size for _, size in saved)
    lines: list[str] = []
    lines.append(f"[ok]{GLYPHS.ok} {len(saved)} saved[/]   [err]{GLYPHS.fail} {len(failed)} failed[/]")
    if saved:
        lines.append(f"[muted]Total size {_format_size(total_bytes)}[/]")

    console.print("")
    console.print(
        Panel(
            "\n".join(lines),
            title="[brand]Summary[/]",
            border_style="brand",
            box=box.ROUNDED,
            padding=(0, 2),
            expand=False,
        )
    )

    if files is not None:
        console.print(files)

    if failed:
        console.print("[warn]Failed URLs[/]")
        for url, reason in failed:
            console.print(f"  [err]{GLYPHS.fail}[/] [value]{url}[/]")
            console.print(f"    [muted]{reason}[/]")

    if not failed and saved:
        console.print(
            Text(f"Files are in {Path.cwd() / DEFAULT_OUTPUT_DIR}", style="muted"),
            no_wrap=True,
            overflow="ellipsis",
        )


def _emit_error_tip(
    error_msg: str,
    cookies_from_browser: Optional[str],
    cookies_file: Optional[str],
    shown_tips: set[str],
) -> None:
    """Print an actionable tip matching the failure reason once per category per run."""
    msg_lower = error_msg.lower()

    def _show(category: str, text: str) -> None:
        if category not in shown_tips:
            shown_tips.add(category)
            console.print(f"[warn]Tip:[/] [muted]{text}[/]")

    browser_label = (cookies_from_browser or "your browser").strip()

    if "could not copy chrome cookie database" in msg_lower:
        _show(
            "cookie_lock",
            f"{browser_label} may be locking its cookie database. Close all {browser_label} "
            f"windows/background processes (or run `taskkill /IM brave.exe /F` for Brave), "
            f"or export a cookies.txt file and pass `--cookies cookies.txt`.",
        )
    elif "failed to decrypt with dpapi" in msg_lower:
        _show(
            "cookie_dpapi",
            f"{browser_label} cookies on Windows could not be decrypted with DPAPI. "
            f"Export YouTube cookies to `cookies.txt` from a Brave Private Window and run with "
            f"`--cookies cookies.txt`, or pass `--cookies-from-browser firefox` if using Firefox.",
        )
    elif "cookie" in msg_lower and ("invalid" in msg_lower or "netscape" in msg_lower or "no such file" in msg_lower):
        target = cookies_file or "cookies.txt"
        _show(
            "cookie_file",
            f"Check that `{target}` exists, is readable, and was exported in Netscape format. "
            f"Re-export your YouTube cookies from a Private Window if the file is missing or expired.",
        )

    if "requested format is not available" in msg_lower or "no downloadable audio stream" in msg_lower:
        _show(
            "format_unavailable",
            "YouTube may have changed its player/signature challenge or restricted stream formats for this session. "
            'Update `yt-dlp` (`py -m pip install -U "yt-dlp[default]"`), ensure `deno` or `node` is installed on PATH, '
            "or try `--remote-components ejs:github` (with or without `--cookies cookies.txt`).",
        )

    if (
        "sign in to confirm you're not a bot" in msg_lower
        or "confirm your age" in msg_lower
        or "http error 403" in msg_lower
        or "forbidden" in msg_lower
    ):
        _show(
            "bot_or_403",
            "YouTube may be throttling requests or requiring a session/age check. "
            "Try passing `--cookies cookies.txt` from a signed-in session, increasing `--sleep-interval` "
            "(for example `--sleep-interval 4`), or running with `--remote-components ejs:github`.",
        )

    if (
        "video unavailable" in msg_lower
        or "private video" in msg_lower
        or "this video is not available" in msg_lower
        or "unsupported url" in msg_lower
        or "is not a valid url" in msg_lower
    ):
        _show(
            "url_or_access",
            "Check that the link is a public, working YouTube link. If it is private or "
            "members-only, pass `--cookies cookies.txt` from an account that can watch it.",
        )

    if (
        "timed out" in msg_lower
        or "connection" in msg_lower
        or "temporary failure" in msg_lower
        or "name or service not known" in msg_lower
        or "http error 429" in msg_lower
        or "http error 5" in msg_lower
    ):
        _show(
            "network_or_rate",
            "A network timeout, DNS/connection hiccup, or rate limit occurred. Check your internet connection, "
            "increase `--sleep-interval` to slow down batch requests, or re-run the failed URLs shortly.",
        )

    if "conversion to mp3 failed" in msg_lower or "empty file" in msg_lower or "postprocessing" in msg_lower:
        _show(
            "postprocess_mp3",
            "FFmpeg may have failed while converting or tagging the MP3. Verify `ffmpeg -version` works in your "
            "terminal, ensure `downloads/` is writable and has free disk space, and re-run with `--allow-duplicates` if needed.",
        )

    if not shown_tips:
        _show(
            "general_fallback",
            'Try updating `yt-dlp` (`py -m pip install -U "yt-dlp[default]"`), verify FFmpeg and Deno/Node are installed, '
            "and test the URL with `--cookies cookies.txt` and `--remote-components ejs:github`.",
        )


def _fail(title: str, lines: list[str]) -> None:
    """Print a small error panel with plain instructions."""
    console.print(
        Panel(
            "\n".join(lines),
            title=f"[err]{GLYPHS.fail} {title}[/]",
            border_style="err",
            box=box.ROUNDED,
            padding=(0, 2),
            expand=False,
        )
    )


def check_ffmpeg() -> bool:
    """Verify that ffmpeg is installed and executable before downloading."""
    ffmpeg_path = shutil.which("ffmpeg")
    if not ffmpeg_path:
        _fail(
            "FFmpeg not found",
            [
                "FFmpeg is missing from your PATH.",
                "[muted]Install it, then open a new terminal:[/]",
                "  Windows: winget install Gyan.FFmpeg",
                "  macOS:   brew install ffmpeg",
                "  Linux:   sudo apt install ffmpeg",
            ],
        )
        return False

    try:
        result = subprocess.run(
            [ffmpeg_path, "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        _fail(
            "FFmpeg failed to start",
            [
                f"The FFmpeg check could not run: {exc}",
                "[muted]Reinstall FFmpeg, then test `ffmpeg -version` in your terminal.[/]",
            ],
        )
        return False

    if result.returncode != 0:
        stderr_msg = (result.stderr or "").strip()
        detail = f": {stderr_msg}" if stderr_msg else ""
        _fail(
            "FFmpeg check failed",
            [
                f"`ffmpeg -version` exited with code {result.returncode}{detail}",
                "[muted]Reinstall FFmpeg (Windows: `winget install Gyan.FFmpeg`).[/]",
            ],
        )
        return False

    return True


def _detect_js_runtimes(js_runtimes: Optional[list[str]]) -> Optional[dict[str, dict[str, str]]]:
    """Resolve explicit --js-runtimes or auto-detect deno/node on PATH."""
    if js_runtimes:
        parsed: dict[str, dict[str, str]] = {}
        for entry in js_runtimes:
            item = entry.strip()
            if not item:
                continue
            if ":" in item:
                runtime_name, runtime_path = item.split(":", 1)
                runtime_name = runtime_name.strip().lower()
                runtime_path = runtime_path.strip()
                if runtime_name:
                    parsed[runtime_name] = {"path": runtime_path} if runtime_path else {}
            else:
                parsed[item.lower()] = {}
        return parsed or None

    detected: dict[str, dict[str, str]] = {}
    for runtime_name in ("deno", "node"):
        found_path = shutil.which(runtime_name)
        if found_path:
            detected[runtime_name] = {"path": found_path}
            break

    if not detected:
        console.print(
            "[warn]Tip[/] [muted]No JavaScript runtime (deno or node) was found on PATH. "
            "Install Deno (`winget install DenoLand.Deno` or `brew install deno`) or pass `--js-runtimes node`.[/]"
        )
        return None

    return detected


def sanitize_filename(name: str, max_length: int = MAX_FILENAME_STEM_LENGTH) -> str:
    """Return a filesystem-safe filename stem stripped of forbidden and control chars."""
    if not name:
        return "untitled_audio"

    # Strip ASCII control characters (0x00-0x1F and 0x7F) first.
    cleaned = CONTROL_CHARS_RE.sub("", name)
    # Replace characters invalid on Windows/macOS/Linux filesystems with underscores.
    cleaned = INVALID_FILENAME_CHARS_RE.sub("_", cleaned)
    # Collapse repeated whitespace and trim leading/trailing spaces and dots.
    cleaned = WHITESPACE_RE.sub(" ", cleaned).strip(" .")

    if len(cleaned) > max_length:
        cleaned = cleaned[:max_length].rstrip(" .")

    return cleaned or "untitled_audio"


def _resolve_output_mp3_path(info_dict: dict, output_dir: Path, fallback_stem: str) -> Path:
    """Determine the final .mp3 path produced by yt-dlp and FFmpegExtractAudio."""
    requested_downloads = info_dict.get("requested_downloads") or []
    for item in requested_downloads:
        filepath = item.get("filepath") or item.get("__files_to_move", {}).get(item.get("filepath", ""))
        if filepath:
            candidate = Path(filepath)
            if candidate.suffix.lower() == ".mp3" and candidate.exists():
                return candidate
            mp3_candidate = candidate.with_suffix(".mp3")
            if mp3_candidate.exists():
                return mp3_candidate

    raw_title = info_dict.get("title") or fallback_stem
    safe_stem = sanitize_filename(str(raw_title))
    return output_dir / f"{safe_stem}.mp3"


def _build_ydl_options(
    output_dir: Path,
    captured_errors: list[str],
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    resolved_js_runtimes: Optional[dict[str, dict[str, str]]] = None,
    remote_components: Optional[list[str]] = None,
    player_clients: Optional[list[str]] = None,
    progress_hook=None,
) -> dict:
    """Construct YoutubeDL options with MP3 extraction, metadata, and anti-block settings."""

    class _QuietLogger:
        """Forward yt-dlp status messages cleanly while capturing error lines."""

        def debug(self, msg: str) -> None:
            # yt-dlp prefixes non-debug progress/info messages with "[debug] " only when debug=True.
            if msg and not msg.startswith("[debug] "):
                console.print(f"[muted]{msg.strip()}[/]")

        def info(self, msg: str) -> None:
            if msg:
                console.print(f"[muted]{msg.strip()}[/]")

        def warning(self, msg: str) -> None:
            if msg:
                console.print(f"[warn]Warning[/] [muted]{msg}[/]")

        def error(self, msg: str) -> None:
            if msg:
                captured_errors.append(msg)

    # Pre-sanitize template so output filenames never contain illegal characters.
    # yt-dlp replaces %(ext)s with "mp3" once FFmpegExtractAudio finishes.
    outtmpl = str(output_dir / "%(title).120B.%(ext)s")

    ydl_opts: dict = {
        # Prefer best audio-only stream; fall back to best combined stream if needed.
        "format": "bestaudio/best",
        # Prevent downloading entire playlists when a watch?v=...&list=... URL is passed.
        "noplaylist": True,
        # Overwrite cleanly if re-run so partial or stale files don't linger.
        "overwrites": True,
        # Keep filenames safe on Windows.
        "windowsfilenames": os.name == "nt",
        # Retry transient HTTP fragments/chunks to handle short-lived edge 403/timeout hiccups.
        "retries": 5,
        "fragment_retries": 5,
        # Use custom logger so progress prints cleanly and errors can be surfaced clearly.
        "quiet": False,
        # The rich progress bar replaces yt-dlp's own text progress.
        "noprogress": True,
        "logger": _QuietLogger(),
        "outtmpl": outtmpl,
        "postprocessors": [
            {
                # Convert extracted audio to MP3 at 192 kbps using FFmpeg.
                "key": "FFmpegExtractAudio",
                "preferredcodec": "mp3",
                "preferredquality": "192",
            },
            {
                # Embed available metadata (such as title and artist) into the output MP3.
                "key": "FFmpegMetadata",
                "add_metadata": True,
            },
        ],
    }

    if progress_hook is not None:
        # Display only: report download progress to the rich bar.
        ydl_opts["progress_hooks"] = [progress_hook]

    if resolved_js_runtimes is not None:
        # Pass JS runtime mapping so yt-dlp can solve YouTube JS/n challenges.
        ydl_opts["js_runtimes"] = resolved_js_runtimes

    if remote_components:
        # Allow yt-dlp remote components (e.g., ejs:github) when requested.
        ydl_opts["remote_components"] = remote_components

    if cookies_file:
        # Use a Netscape-format cookies.txt file when specified.
        ydl_opts["cookiefile"] = cookies_file
    elif cookies_from_browser:
        # Pass browser session cookies when authenticated or anti-bot session cookies help.
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser.strip(),)

    if player_clients:
        # Override YouTube player client order only during fallback retries when needed.
        ydl_opts["extractor_args"] = {"youtube": {"player_client": player_clients}}

    return ydl_opts


def _run_single_attempt(
    url: str,
    output_dir: Path,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    resolved_js_runtimes: Optional[dict[str, dict[str, str]]] = None,
    remote_components: Optional[list[str]] = None,
    player_clients: Optional[list[str]] = None,
    progress_hook=None,
) -> Tuple[bool, Optional[Path], str]:
    """Run one yt-dlp extraction + MP3 postprocessing attempt for url."""
    captured_errors: list[str] = []
    ydl_opts = _build_ydl_options(
        output_dir=output_dir,
        captured_errors=captured_errors,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
        resolved_js_runtimes=resolved_js_runtimes,
        remote_components=remote_components,
        player_clients=player_clients,
        progress_hook=progress_hook,
    )

    try:
        with yt_dlp.YoutubeDL(ydl_opts) as ydl:
            info_dict = ydl.extract_info(url, download=True)
    except yt_dlp.utils.DownloadError as exc:
        detail = captured_errors[-1] if captured_errors else str(exc)
        return False, None, detail
    except KeyboardInterrupt:
        raise
    except Exception as exc:  # noqa: BLE001 - per-URL resilience must catch unexpected errors
        detail = captured_errors[-1] if captured_errors else f"Unexpected error: {exc}"
        return False, None, detail

    if not isinstance(info_dict, dict):
        return False, None, "No media metadata or audio stream was returned for this URL."

    # Guard against entries/formats that have neither audio nor video streams.
    formats = info_dict.get("formats") or []
    has_any_stream = bool(info_dict.get("requested_formats") or info_dict.get("url") or formats)
    if not has_any_stream:
        return False, None, "No downloadable audio stream was found for this video."

    mp3_path = _resolve_output_mp3_path(info_dict, output_dir, fallback_stem="audio")

    # If yt-dlp sanitized the title slightly differently than sanitize_filename(), check disk.
    if not mp3_path.exists():
        title = info_dict.get("title")
        if title:
            alt_path = output_dir / f"{sanitize_filename(str(title))}.mp3"
            if alt_path.exists():
                mp3_path = alt_path

    if not mp3_path.exists() or mp3_path.stat().st_size == 0:
        detail = captured_errors[-1] if captured_errors else "Audio conversion to MP3 failed or produced an empty file."
        return False, None, detail

    return True, mp3_path, ""


def download_mp3(
    url: str,
    output_dir: Path,
    cookies_from_browser: Optional[str] = None,
    cookies_file: Optional[str] = None,
    resolved_js_runtimes: Optional[dict[str, dict[str, str]]] = None,
    remote_components: Optional[list[str]] = None,
    progress_hook=None,
) -> Tuple[bool, Optional[Path], str]:
    """Download a single YouTube URL as a 192 kbps MP3 in output_dir.

    Automatically retries with alternate YouTube player clients if an HTTP 403
    stream-download error occurs on the default client selection.
    Returns a tuple of (success, output_path, error_message).
    """
    output_dir.mkdir(parents=True, exist_ok=True)

    ok, saved_path, error_msg = _run_single_attempt(
        url=url,
        output_dir=output_dir,
        cookies_from_browser=cookies_from_browser,
        cookies_file=cookies_file,
        resolved_js_runtimes=resolved_js_runtimes,
        remote_components=remote_components,
        player_clients=None,
        progress_hook=progress_hook,
    )
    if ok:
        return True, saved_path, ""

    # When YouTube rejects a media stream URL with HTTP 403, re-extracting with
    # alternative player clients can sometimes obtain an unblocked stream URL.
    if "403" in error_msg:
        fallback_client_sets: list[list[str]] = [
            ["tv_samsung", "mweb", "web_safari"],
            ["android", "ios"],
        ]
        for clients in fallback_client_sets:
            console.print(
                f"[warn]Retrying[/] [muted]with fallback YouTube player clients ({', '.join(clients)}) "
                "after HTTP 403…[/]"
            )
            time.sleep(1.5)
            retry_ok, retry_path, retry_err = _run_single_attempt(
                url=url,
                output_dir=output_dir,
                cookies_from_browser=cookies_from_browser,
                cookies_file=cookies_file,
                resolved_js_runtimes=resolved_js_runtimes,
                remote_components=remote_components,
                player_clients=clients,
                progress_hook=progress_hook,
            )
            if retry_ok:
                return True, retry_path, ""
            if retry_err:
                error_msg = retry_err

    return False, None, error_msg


def _build_parser() -> argparse.ArgumentParser:
    """Create the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="yt2mp3.py",
        description="Download one or more YouTube videos as 192 kbps MP3 files into downloads/.",
        epilog=(
            "Examples:\n"
            '  py yt2mp3.py "https://www.youtube.com/watch?v=abc123" "https://youtu.be/def456"\n'
            "  py yt2mp3.py https://youtu.be/abc123 https://youtu.be/def456\n"
            "  py yt2mp3.py --cookies cookies.txt --remote-components ejs:github https://youtu.be/yT_AfrHbAyA"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "urls",
        nargs="*",
        metavar="URL",
        help="One or more YouTube video URLs (quoted or unquoted).",
    )
    parser.add_argument(
        "--cookies-from-browser",
        dest="cookies_from_browser",
        default=None,
        metavar="BROWSER",
        help="Optional browser name to read cookies from (e.g., firefox, brave, edge, chrome).",
    )
    parser.add_argument(
        "--cookies",
        dest="cookies_file",
        default=None,
        metavar="FILE",
        help="Optional path to a Netscape-format cookies.txt file.",
    )
    parser.add_argument(
        "--js-runtimes",
        dest="js_runtimes",
        action="append",
        default=None,
        metavar="RUNTIME[:PATH]",
        help="Optional JS runtime for YouTube challenge solving (e.g., deno, node).",
    )
    parser.add_argument(
        "--remote-components",
        dest="remote_components",
        action="append",
        default=None,
        metavar="COMPONENT",
        help="Optional yt-dlp remote component (e.g., ejs:github).",
    )
    parser.add_argument(
        "--sleep-interval",
        dest="sleep_interval",
        type=float,
        default=2.0,
        metavar="SECONDS",
        help="Seconds to pause between videos in a batch to reduce bot checks (default: 2.0).",
    )
    parser.add_argument(
        "--allow-duplicates",
        dest="allow_duplicates",
        action="store_true",
        help="Process duplicate URLs even if they appear more than once in the arguments.",
    )
    return parser


def _clean_url(value: str) -> str:
    """Strip wrapping quotes so a pasted link works as-is."""
    text = value.strip()
    for pair in (('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u2018", "\u2019")):
        if len(text) >= 2 and text.startswith(pair[0]) and text.endswith(pair[1]):
            text = text[1:-1].strip()
    return text


def _heal_split_urls(raw_urls: list[str]) -> list[str]:
    """Re-join a link that the shell split on '&' or '?'."""
    healed: list[str] = []
    for item in raw_urls:
        if healed and (item.startswith("&") or item.startswith("?")) and healed[-1].lower().startswith("http"):
            healed[-1] = f"{healed[-1]}{item}"
        else:
            healed.append(item)
    return healed


def _prompt_for_urls() -> list[str]:
    """Ask for links when the user starts the tool with no arguments."""
    console.print("[muted]Paste one YouTube link, or press Enter twice to quit.[/]")
    while True:
        try:
            answer = console.input("[step]Link[/] [muted]›[/] ")
        except (EOFError, KeyboardInterrupt):
            console.print("")
            return []
        text = _clean_url(answer)
        if not text:
            return []
        return text.split()


def _show_usage_error() -> None:
    """Print the short usage block for a run with no links."""
    _fail(
        "No YouTube link",
        [
            "The tool needs at least one YouTube link.",
            "",
            "[muted]Run it like this:[/]",
            '  py yt2mp3.py "https://youtu.be/abc123"',
            "  py yt2mp3.py https://youtu.be/abc123 https://youtu.be/def456",
            "",
            '[muted]See all options with "py yt2mp3.py --help".[/]',
        ],
    )


def main(argv: Optional[list[str]] = None) -> int:
    """Parse arguments, verify FFmpeg, process URLs sequentially, and print a summary."""
    parser = _build_parser()
    args = parser.parse_args(argv)

    raw_urls = _heal_split_urls([_clean_url(u) for u in args.urls if u and u.strip()])
    if not raw_urls:
        if sys.stdin.isatty():
            _show_header([])
            _show_help_once()
            raw_urls = _heal_split_urls(_prompt_for_urls())
        if not raw_urls:
            _show_usage_error()
            return 1

    if args.allow_duplicates:
        urls = raw_urls
    else:
        seen: set[str] = set()
        urls = []
        for u in raw_urls:
            if u not in seen:
                seen.add(u)
                urls.append(u)
        skipped_duplicates = len(raw_urls) - len(urls)
        if skipped_duplicates > 0:
            console.print(
                f"[warn]Note[/] [muted]Skipping {skipped_duplicates} duplicate URL(s). "
                "Use --allow-duplicates to force.[/]"
            )

    if not check_ffmpeg():
        return 1

    resolved_js_runtimes = _detect_js_runtimes(args.js_runtimes)

    output_dir = DEFAULT_OUTPUT_DIR
    try:
        output_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        _fail(
            "Could not create the output folder",
            [
                f"{output_dir} could not be created: {exc}",
                "[muted]Check folder permissions and free disk space, then try again.[/]",
            ],
        )
        return 1

    console.print("")
    _show_header(urls)
    _show_help_once()

    total = len(urls)
    success_count = 0
    failed_urls: list[Tuple[str, str]] = []
    saved_files: list[tuple[Path, int]] = []
    sleep_seconds = max(0.0, float(args.sleep_interval))
    shown_tips: set[str] = set()

    for index, url in enumerate(urls, start=1):
        if index > 1 and sleep_seconds > 0:
            time.sleep(sleep_seconds)

        _show_job(index, total, url)
        ok, saved_path, error_msg = _run_download(
            url=url,
            output_dir=output_dir,
            cookies_from_browser=args.cookies_from_browser,
            cookies_file=args.cookies_file,
            resolved_js_runtimes=resolved_js_runtimes,
            remote_components=args.remote_components,
        )
        if ok and saved_path is not None:
            success_count += 1
            size = saved_path.stat().st_size
            saved_files.append((saved_path, size))
            _finish_animation(saved_path, size)
            _show_saved(saved_path, size)
        else:
            err_text = error_msg or "Unknown error"
            failed_urls.append((url, err_text))
            _show_error(url, err_text)
            _emit_error_tip(
                error_msg=err_text,
                cookies_from_browser=args.cookies_from_browser,
                cookies_file=args.cookies_file,
                shown_tips=shown_tips,
            )

    _show_summary(saved_files, failed_urls)
    return 0 if not failed_urls else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        console.print("")
        console.print(
            f"[warn]Stopped[/] [muted]by Ctrl+C. Finished files stay in {DEFAULT_OUTPUT_DIR}/.[/]"
        )
        sys.exit(130)
