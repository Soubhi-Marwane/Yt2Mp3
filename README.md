# Yt2Mp3

One Python file that turns a list of YouTube links into tagged 192 kbps MP3 files in `downloads/`.

![Python](https://img.shields.io/badge/python-3.9%2B-3776AB?style=flat-square&logo=python&logoColor=white)
![Output](https://img.shields.io/badge/output-mp3%20192%20kbps-0B7285?style=flat-square)
![Engine](https://img.shields.io/badge/engine-yt--dlp-CE3D3D?style=flat-square)
![Audio](https://img.shields.io/badge/audio-ffmpeg-2F9E44?style=flat-square)
![Platform](https://img.shields.io/badge/platform-windows%20%7C%20macos%20%7C%20linux-495057?style=flat-square)
![Build](https://img.shields.io/badge/build-no%20ci%20configured-lightgrey?style=flat-square)

`[SINGLE FILE]` `[NO CONFIG]` `[BATCH]` `[RETRY ON 403]`

## Overview

The tool runs one job list, one URL at a time, and prints a summary at the end. Nothing
is written outside `downloads/`.

```text
  argv
   |
   v
+-------------------+     strip wrapping quotes, re-join links split on "&" or "?"
| CLI parsing       | --> drop duplicates (keep --allow-duplicates to skip this)
+-------------------+
   |
   v
+-------------------+     "ffmpeg -version" must exit 0
| Prerequisite      | --> detect deno or node on PATH (JS challenge solving)
| checks            |     create downloads/ (fail early with a plain message)
+-------------------+
   |
   v
+-------------------+     yt-dlp: format bestaudio/best, noplaylist, overwrites
| Extraction and    | --> on HTTP 403: retry with ["tv_samsung","mweb","web_safari"]
| download          |     then with ["android","ios"]
+-------------------+
   |
   v
+-------------------+     FFmpegExtractAudio: mp3 at 192 kbps
| Postprocessing    | --> FFmpegMetadata: embed title/artist tags
+-------------------+
   |
   v
  downloads/<title>.mp3  +  progress bar  +  run summary
```

Step order is fixed: parse the links, check the prerequisites, download, convert, save,
then summarise. There is no interactive question in the middle of a run, so a scripted
batch never waits for input.

What happens on the way through:

- **Duplicate filtering.** The same URL twice in one command is downloaded once. The run
  prints a note with the number it skipped. `--allow-duplicates` keeps every copy.
- **Pacing.** Between two videos the tool sleeps `--sleep-interval` seconds (default
  `2.0`). Slower pacing lowers the chance of a bot check on a long batch.
- **Filename safety.** `%(title).120B` caps the stem at 120 bytes. On Windows the
  `windowsfilenames` option is on, and the script also strips `/\:*?"<>|` and control
  characters, collapses whitespace, and trims trailing dots and spaces. An empty result
  becomes `untitled_audio`.
- **Encoding.** FFmpeg writes a constant 192 kbps MP3, then embeds the metadata yt-dlp
  found. One input URL gives exactly one MP3.
- **403 fallback.** If a media stream URL is rejected with HTTP 403, the tool re-extracts
  with two alternate YouTube player client sets before it gives up. Each retry prints one
  line, so you can see it happen.
- **Failure isolation.** One bad link does not stop the batch. The failure is recorded,
  one short tip is printed for that cause, and the next URL starts.

## Prerequisites and installation

### 1. Python

Python 3.9 or newer. On Windows, the `py` launcher is the short form:

```bash
py --version
```

### 2. FFmpeg

FFmpeg does the MP3 conversion. The tool checks `ffmpeg -version` before it downloads
anything, and stops with an install hint if the check fails.

```bash
# Windows (winget)
winget install Gyan.FFmpeg

# macOS (Homebrew)
brew install ffmpeg

# Debian / Ubuntu
sudo apt install ffmpeg
```

Open a new terminal after the install so `PATH` is refreshed.

### 3. Python packages

```bash
py -m pip install -r requirements.txt
```

`requirements.txt` holds the two runtime packages:

```text
rich>=13.7
yt-dlp[default]>=2024.1.1
```

Or install them directly:

```bash
py -m pip install -U "yt-dlp[default]" rich
```

### 4. A JavaScript runtime `[RECOMMENDED]`

YouTube uses a JavaScript challenge for some streams. yt-dlp solves it with Deno or Node
when one is on `PATH`. The tool detects either one and passes it through. Without one you
see a tip and some videos may fail with "requested format is not available".

```bash
# Windows
winget install DenoLand.Deno
winget install OpenJS.NodeJS.LTS

# macOS
brew install deno
brew install node

# Debian / Ubuntu
sudo apt install nodejs
```

You can also name the runtime yourself, with or without a path:

```bash
py yt2mp3.py --js-runtimes deno https://youtu.be/abc123
py yt2mp3.py --js-runtimes "node:C:\Program Files\nodejs\node.exe" https://youtu.be/abc123
```

## Usage and common commands

### One video

```bash
py yt2mp3.py "https://www.youtube.com/watch?v=abc123"
py yt2mp3.py https://youtu.be/abc123
```

Quotes are optional. The script removes `"`, `'` and smart quotes around a pasted link,
and re-joins a link the shell split on `&` or `?`. So a pasted
`https://www.youtube.com/watch?v=abc123&list=RD...` still works unquoted in most shells,
and `noplaylist` keeps the download to the single video.

### A batch

```bash
py yt2mp3.py https://youtu.be/abc123 https://youtu.be/def456 https://youtu.be/ghi789
```

### Slow the batch down

```bash
py yt2mp3.py --sleep-interval 5 https://youtu.be/abc123 https://youtu.be/def456
```

Useful when YouTube starts answering with 429 or "sign in to confirm you're not a bot".

### Keep duplicate links

```bash
py yt2mp3.py --allow-duplicates https://youtu.be/abc123 https://youtu.be/abc123
```

### Cookies from a file `[RECOMMENDED]`

```bash
py yt2mp3.py --cookies cookies.txt https://youtu.be/abc123
```

A Netscape-format `cookies.txt` exported from a signed-in session is the most reliable
fix for private, members-only and age-restricted videos. See the next section.

### Cookies from the browser

```bash
py yt2mp3.py --cookies-from-browser firefox https://youtu.be/abc123
```

Read the section below before you use this on Windows.

### Remote components

```bash
py yt2mp3.py --remote-components ejs:github https://youtu.be/abc123
```

Lets yt-dlp fetch the challenge solver component from GitHub. Use it when `--js-runtimes`
alone still fails.

### Combinations

```bash
py yt2mp3.py --cookies cookies.txt --remote-components ejs:github --sleep-interval 4 \
  https://youtu.be/abc123 https://youtu.be/def456
```

### Windows PowerShell note `[WINDOWS NOTE]`

PowerShell reads `&` as an operator. Wrap such links in single quotes:

```powershell
py yt2mp3.py 'https://www.youtube.com/watch?v=abc123&list=RDabc123'
```

In `cmd.exe` and Git Bash, double quotes are fine.

### Interactive start

Run the tool with no arguments in a terminal and it asks for one link, then exits. This
is only for a quick single download; a batch needs the arguments.

## CLI reference

| Flag                             | Type                | Default                         | Behaviour                                                                                                                                                                                          |
| :------------------------------- | :------------------ | :------------------------------ | :------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `URL` (positional)               | one or more strings | none                            | Links to download. Quotes are optional. Duplicates are dropped unless `--allow-duplicates` is set. A run with no URL prints the usage panel and exits with code 1.                                 |
| `--cookies-from-browser BROWSER` | string              | none                            | Read cookies from a browser profile: `firefox`, `brave`, `chrome`, `edge`, `chromium`, `opera`, `safari`, `vivaldi`, `whale`. Needs a closed browser on Chromium-based builds, or use `--cookies`. |
| `--cookies FILE`                 | path                | none                            | Use a Netscape-format `cookies.txt`. It wins over `--cookies-from-browser` when both are given.                                                                                                    |
| `--js-runtimes RUNTIME[:PATH]`   | string, repeatable  | auto-detect `deno`, then `node` | Name the JS runtime for YouTube challenge solving. `node:C:\path\node.exe` sets an explicit binary. No detection and no flag prints a tip and continues.                                           |
| `--remote-components COMPONENT`  | string, repeatable  | none                            | Pass a yt-dlp remote component, for example `ejs:github`.                                                                                                                                          |
| `--sleep-interval SECONDS`       | float               | `2.0`                           | Pause between two videos in a batch. `0` disables the pause. Negative values are treated as `0`.                                                                                                   |
| `--allow-duplicates`             | flag                | off                             | Process a URL again when it appears more than once.                                                                                                                                                |
| `--help`                         | flag                | -                               | Print all options and the examples block.                                                                                                                                                          |

Exit codes:

| Code  | Meaning                                                                                            |
| :---- | :------------------------------------------------------------------------------------------------- |
| `0`   | Every URL produced an MP3.                                                                         |
| `1`   | At least one URL failed, no URL was given, or a prerequisite check failed (FFmpeg, output folder). |
| `130` | Stopped with Ctrl+C. Files already saved stay in `downloads/`.                                     |

## Cookies and Windows troubleshooting

### Why `--cookies-from-browser` fails on Windows browsers

Chromium-based browsers (Chrome, Brave, Edge, Vivaldi) keep cookies in an SQLite database
next to a lock file. Two things break the read:

1. **Locked database.** While the browser runs, it holds the cookies database open and
   yt-dlp cannot copy it. yt-dlp reports `Could not copy Chrome cookie database`.
2. **DPAPI encryption.** The cookie values are encrypted with the Windows Data Protection
   API, keyed to your user profile. If the browser runs under a different profile, or a
   recent browser version changed the encryption scheme, the copy fails with
   `Failed to decrypt with DPAPI`.

Firefox keeps cookies in an unencrypted `cookies.sqlite` and is far less affected. That is
why `--cookies-from-browser firefox` is the safer browser option.

### The reliable route: export `cookies.txt` `[WORKAROUND]`

1. Install a Netscape-format cookie exporter extension for your browser.
2. Open a **Private / Incognito** window and sign in to YouTube there.
   Page 2 of the export is what you want: a signed-in session, not a fresh anonymous one.
3. Export cookies for `youtube.com` and save the file as `cookies.txt` next to
   `yt2mp3.py`.
4. Run:

```bash
py yt2mp3.py --cookies cookies.txt https://youtu.be/abc123
```

If the copy step still fails with a lock error, fully close the browser first. On Windows,
check for background processes before you retry:

```bash
tasklist | findstr /I brave
taskkill /IM brave.exe /F
```

Treat `cookies.txt` like a password: it grants access to your Google session. Keep it out
of git, and delete it when you no longer need it.

### Failure modes and fixes

The script prints one tip per cause per run. This table repeats those tips and adds the
reason behind each one.

| Error signature in the output                                                           | Cause                                                                                | Fix                                                                                                                                                                         |
| :-------------------------------------------------------------------------------------- | :----------------------------------------------------------------------------------- | :-------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `Could not copy Chrome cookie database`                                                 | The browser holds its cookie database open.                                          | Close every window and background process of that browser, or export `cookies.txt` and use `--cookies`.                                                                     |
| `Failed to decrypt with DPAPI`                                                          | Windows cookie encryption could not be read with your profile key.                   | Export `cookies.txt` from a Private window and use `--cookies cookies.txt`, or switch to `--cookies-from-browser firefox`.                                                  |
| `cookies.txt` missing, unreadable, or not Netscape format                               | Wrong path, expired export, or an HTML/JSON file.                                    | Re-export in Netscape format, check the path, and confirm the file starts with `# Netscape HTTP Cookie File`.                                                               |
| `Requested format is not available` / `No downloadable audio stream`                    | YouTube changed its player or signature challenge, or the stream needs a JS runtime. | Update yt-dlp (`py -m pip install -U "yt-dlp[default]"`), install `deno` or `node`, or add `--remote-components ejs:github`.                                                |
| `Sign in to confirm you're not a bot`, `HTTP Error 403`, `Forbidden`                    | Rate limit, IP reputation, or an age/session check.                                  | Use `--cookies cookies.txt`, raise `--sleep-interval`, or add `--remote-components ejs:github`. HTTP 403 stream errors already trigger the automatic player-client retries. |
| `This video is unavailable`, `Private video`, `Unsupported URL`, `is not a valid URL`   | The link is dead, private, members-only, or not a YouTube link.                      | Check the link in a browser. For private or members-only videos, use cookies from an account that can play them.                                                            |
| `timed out`, `Temporary failure in name resolution`, `HTTP Error 429`, `HTTP Error 5xx` | Network problem, DNS failure, or a rate limit.                                       | Check the connection, raise `--sleep-interval`, and re-run the failed URLs later.                                                                                           |
| `Conversion to MP3 failed`, `empty file`, postprocessing error                          | FFmpeg failed, or the disk is full.                                                  | Run `ffmpeg -version`, free disk space, and make sure `downloads/` is writable.                                                                                             |
| `FFmpeg not found` before any download                                                  | FFmpeg is not on `PATH`.                                                             | Install it (`winget install Gyan.FFmpeg`), then open a new terminal.                                                                                                        |
| `Could not create the output folder`                                                    | No permission, or a file named `downloads` already exists.                           | Fix the permissions, remove the blocking file, then retry.                                                                                                                  |
| `No JavaScript runtime (deno or node) was found on PATH`                                | Neither runtime is installed.                                                        | Install Deno or Node, or pass `--js-runtimes node`. The run continues, but some streams may fail.                                                                           |

None of these print a traceback. A per-URL failure becomes a short panel with "What
happened" and "What to do", followed by the tip line.

## Output and file handling

### Where files go

```text
Yt2Mp3/
  yt2mp3.py
  requirements.txt
  downloads/
    Track one.mp3
    Track two.mp3
```

`downloads/` is created next to the working directory when you run the tool, and it is
created again on any run where it is missing. The folder name is a constant in the script;
the summary prints the full path at the end of a run that saved at least one file.

An existing MP3 with the same name is overwritten, because `overwrites` is on. Two videos
with the same title in one run give one file, which is normally a sign that the second
link was a duplicate.

### How titles become file names

| Input title                       | Saved name                                         |
| :-------------------------------- | :------------------------------------------------- |
| `Song: Live / 2024`               | `Song_ Live _ 2024.mp3`                            |
| `  spaced   out  `                | `spaced out.mp3`                                   |
| Title longer than 120 bytes       | cut at 120 bytes, trailing dots and spaces removed |
| Empty after cleaning, or no title | `untitled_audio.mp3`                               |

Forbidden characters (`/ \ : * ? " < > |`) become `_`. Control characters are removed.
Windows-safe mode is on when you run on Windows.

### What the summary reports

The end-of-run panel shows the number saved and the number failed, the total size of the
saved files, and the folder path. Below the panel a table lists each saved file with its
size, in the order it finished. When something failed, the failed URLs follow with the
reason yt-dlp gave.

Run this on a Windows machine to confirm the saved size matches the file:

```bash
py yt2mp3.py https://youtu.be/abc123
dir downloads
```

### Terminal behaviour

- `NO_COLOR=1` turns colour off. The layout and text stay the same.
- In a terminal narrower than 72 columns the header collapses to two plain lines.
- The size, speed and time-left columns drop off as the terminal narrows, so the percent
  always fits.
- `NO_EMOJI=1`, `TERM=dumb`, or a non-UTF-8 output encoding switches the status glyphs to
  plain ASCII (`[ok]`, `[x]`, `->`).
- Progress, spinner and the short done animation take no measurable download time and are
  skipped when the output is not a terminal.

### No new flags for behaviour

The tool always makes a 192 kbps MP3. There is no format or quality question, because the
output would change. Audio-only is the default: `bestaudio/best` picks the best audio
stream, and a video-only source still converts, just with the audio track.

## Limitations

- One output format. MP3 at 192 kbps is fixed in the script.
- No playlist support. `noplaylist` is on, so a `watch?v=...&list=...` link gives one video.
- No download resume across runs. An interrupted file is downloaded again next time.
- No progress for very short videos. A file that finishes in well under a second may skip
  the bar entirely and go straight to the saved line.
- The tool trusts `ffmpeg` on `PATH`. A broken FFmpeg build fails at conversion, not at the
  check, because the check only asks for a version string.

## Files in this project

| File               | Purpose                                                      |
| :----------------- | :----------------------------------------------------------- |
| `yt2mp3.py`        | The whole tool: CLI, prerequisite checks, download, display. |
| `requirements.txt` | Two runtime packages: `rich` and `yt-dlp[default]`.          |
| `README-yt2mp3.md` | This file. Rename it to `README.md` beside `yt2mp3.py`.      |

## Checks before you share a change

```bash
py -m py_compile yt2mp3.py
ruff check --select F,B,E9 yt2mp3.py
py yt2mp3.py --help
py yt2mp3.py "not-a-link"
```

The last command must print one error panel, one tip, a summary with `0 saved / 1 failed`,
and exit with code 1. No traceback.

## Legal Notice

This tool is provided for personal and lawful use only, and this note is for general information rather than legal advice.

- **Copyright & Permissions:** You are responsible for following applicable copyright and intellectual property laws in your jurisdiction. Only download audio from videos you own, have explicit permission to download, or that are released under a license permitting such use.
- **Platform Terms:** Using third-party tools to fetch or convert streams may fall outside a platform's Terms of Service and can result in rate limits, blocks, or session restrictions.
