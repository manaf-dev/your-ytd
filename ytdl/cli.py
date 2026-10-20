"""Command-line entry point.

Wires everything together: resolves inputs (flags or guided prompts),
probes the URL, picks playlist entries and quality, then loops over
downloads. main() stays a short pipeline; each step lives in its own
helper below.
"""

import argparse
import sys
from pathlib import Path

from . import downloader, ui

DEFAULT_DEST = str(Path.home() / "Downloads")


def ffmpeg_install_hint():
    """Return the ffmpeg install command that fits the current OS."""
    if sys.platform == "win32":
        return "winget install Gyan.FFmpeg   (then open a new terminal)"
    if sys.platform == "darwin":
        return "brew install ffmpeg"
    return "sudo apt install ffmpeg"


def build_parser():
    """Build the argparse CLI definition."""
    parser = argparse.ArgumentParser(
        prog="ytdl",
        description=(
            "YouTube downloader (video or playlist). Run bare for guided\n"
            "prompts; pass flags to skip them."
        ),
        epilog=(
            "examples:\n"
            "  ytdl                              fully guided prompts\n"
            "  ytdl URL                          interactive, default destination\n"
            "  ytdl URL -d ~/Videos -q 1080      fixed quality and destination\n"
            "  ytdl PLAYLIST_URL -s all -q audio download whole list, audio only\n"
            "  ytdl PLAYLIST_URL -s 1,3,5-8 -q 720\n"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "url",
        nargs="?",
        default=None,
        help="YouTube video or playlist URL (prompted for if omitted)",
    )
    parser.add_argument(
        "-d",
        "--dest",
        default=None,
        help="destination directory (default: ~/Downloads; prompted for if omitted)",
    )
    parser.add_argument(
        "-q",
        "--quality",
        metavar="Q",
        default=None,
        help=(
            "'best', 'audio', or a max height like '1080'/'720p' "
            "(quality menu shown if omitted)"
        ),
    )
    parser.add_argument(
        "-s",
        "--select",
        metavar="SEL",
        default=None,
        help=(
            'playlists only: "all" or items like "1,3,5-8" '
            "(selection prompt shown if omitted)"
        ),
    )
    return parser


def resolve_inputs(args, parser):
    """Return (url, dest Path), prompting for anything not passed as a flag.

    Prompts only when stdin is a terminal; scripted runs fall back to
    defaults and require the URL as an argument.
    """
    interactive = sys.stdin.isatty()

    url = args.url
    if not url:
        if not interactive:
            parser.error("url is required when stdin is not a terminal")
        url = ui.ask_url()

    dest_raw = args.dest
    if dest_raw is None:
        dest_raw = ui.ask_dest(DEFAULT_DEST) if interactive else DEFAULT_DEST
    return url, Path(dest_raw).expanduser()


def choose_targets(info, args, ff):
    """Determine which videos to download and which quality menu to use.

    Returns (selected, options). `selected` is an empty list when the user
    cancels the interactive playlist prompt; hard errors (empty playlist,
    bad --select value) exit the program.
    """
    if not downloader.is_playlist(info):
        if args.select:
            print("Note: ignoring --select because the URL is a single video.")
        print(f"\n{info.get('title') or 'Video'}")
        return [info], downloader.build_video_options(info, ff)

    # Flat playlist entries can contain None for removed/private videos.
    entries = [e for e in (info.get("entries") or []) if e]
    if not entries:
        sys.exit("Playlist appears to be empty or private.")
    title = info.get("title") or "Untitled playlist"

    if args.select:
        try:
            indexes = ui.parse_selection(args.select, len(entries))
        except ValueError as err:
            sys.exit(f"Invalid --select value: {err}")
        selected = [entries[i] for i in indexes]
        if not selected:
            sys.exit("--select matched no videos in this playlist.")
        print(f"\nPlaylist: {title}  ({len(entries)} videos, {len(selected)} selected)")
    else:
        print(f"\nPlaylist: {title}  ({len(entries)} videos)")
        for i, entry in enumerate(entries, 1):
            dur = entry.get("duration")
            dur_s = f" [{downloader.human_duration(dur)}]" if dur else ""
            print(f"  {i:>3}) {entry.get('title') or '(untitled)'}{dur_s}")
        selected = ui.select_playlist(entries)
    # One quality choice covers all videos; generic specs adapt per video.
    return selected, downloader.build_generic_options(ff)


def pick_quality(options, quality_arg):
    """Resolve the quality via --quality, or interactively if not given."""
    if not quality_arg:
        return ui.choose_quality(options)
    choice = ui.match_quality(options, quality_arg)
    if choice is None:
        valid = ", ".join(o.label.split(" (")[0].lower() for o in options)
        sys.exit(f"Invalid quality '{quality_arg}'. Options: {valid}")
    print(f"Quality: {choice.label}")
    return choice


def download_all(selected, dest, spec):
    """Download each video, tolerating individual failures.

    Returns (ok, failed) counts.
    """
    total = len(selected)
    ok = failed = 0
    for i, video in enumerate(selected, 1):
        prefix = f"[{i}/{total}] " if total > 1 else ""
        video_title = video.get("title") or downloader.video_url(video)
        print(f"{prefix}{video_title}")
        try:
            path = downloader.download(downloader.video_url(video), str(dest), spec)
            ok += 1
            where = f"\n  Saved to: {path}" if path else ""
            print(f"  Done.{where}")
        except KeyboardInterrupt:
            raise
        except Exception as err:
            # One bad video should not abort the rest of a playlist.
            failed += 1
            msg = str(err).strip() or err.__class__.__name__
            print(f"  FAILED: {msg}")
    return ok, failed


def main(argv=None):
    """Run one full download session.

    Any argument not supplied as a flag is asked for interactively when
    stdin is a terminal: URL -> destination -> playlist selection -> quality.
    With all flags set (or a non-terminal stdin) nothing is prompted and
    defaults apply.
    """
    parser = build_parser()
    args = parser.parse_args(argv)

    url, dest = resolve_inputs(args, parser)
    try:
        dest.mkdir(parents=True, exist_ok=True)
    except OSError as err:
        sys.exit(f"Cannot use destination directory: {err}")

    ff = downloader.has_ffmpeg()
    if not ff:
        print(
            "Note: ffmpeg not found. Downloads are limited to ~360p/720p\n"
            "combined formats and audio. Install ffmpeg for higher qualities."
        )

    print("Fetching info...")
    try:
        info = downloader.probe(url)
    except Exception as err:
        sys.exit(f"Failed to read URL: {err}")

    selected, options = choose_targets(info, args, ff)
    if not selected:
        print("Nothing to download.")
        return

    if not ff and not downloader.has_video_options(options):
        sys.exit(
            "\nNo downloadable video formats without ffmpeg.\n"
            "YouTube now serves video and audio as separate streams for most\n"
            "videos, so ffmpeg is required to merge them. Install it with:\n"
            f"  {ffmpeg_install_hint()}"
        )

    choice = pick_quality(options, args.quality)
    ok, failed = download_all(selected, dest, choice.spec)
    if len(selected) > 1:
        print(f"\nFinished: {ok} downloaded, {failed} failed.")
    elif failed:
        sys.exit(1)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nCancelled.")
        sys.exit(130)
