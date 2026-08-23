"""yt-dlp wrapper layer.

Everything that talks to YouTube goes through this module: probing URLs for
metadata/format info, building the quality menu, and running the actual
downloads with a compact one-line progress display.
"""

import os
import shutil
import sys

import yt_dlp

# Selector for "highest quality, mp4/m4a preferred" -- used by both menus.
_BEST_SPEC = "bv*[ext=mp4]+ba[ext=m4a]/bv*+ba/b"


def _common_opts():
    """yt-dlp options shared by probing and downloading."""
    return {
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "socket_timeout": 20,
        "retries": 3,
        "fragment_retries": 3,
    }


def has_ffmpeg():
    """Return True if an ffmpeg binary is available on PATH."""
    return shutil.which("ffmpeg") is not None


def probe(url):
    """Fetch metadata for a URL without downloading anything.

    Uses ``extract_flat="in_playlist"`` so playlists are listed quickly from
    a single request (entries carry id/title/duration only), while plain
    videos are still fully resolved including their format list.

    Returns the yt-dlp info dict, which is either a video dict or a playlist
    dict containing ``entries``.
    """
    opts = {
        **_common_opts(),
        # Only flatten playlists, never single videos (they need formats).
        "extract_flat": "in_playlist",
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=False)
    if info is None:
        raise RuntimeError("Could not extract any info from that URL")
    return info


def is_playlist(info):
    """Return True if a probe() result represents a playlist/channel listing."""
    return bool(info.get("_type") == "playlist" or "entries" in info)


def video_url(entry):
    """Best-effort watchable URL for a probed entry (flat entries lack webpage_url)."""
    return (
        entry.get("webpage_url")
        or entry.get("url")
        or f"https://www.youtube.com/watch?v={entry.get('id')}"
    )


def human_size(n):
    """Format a byte count as a short human-readable string ("12.3 MiB")."""
    if n is None:
        return "?"
    value = float(n)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{value:.0f} {unit}" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return "?"


def human_duration(seconds):
    """Format seconds as M:SS or H:MM:SS."""
    seconds = int(seconds or 0)
    hours, rem = divmod(seconds, 3600)
    minutes, secs = divmod(rem, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def _fmt_size(f):
    """Best available byte size for a yt-dlp format dict, else None."""
    return f.get("filesize") or f.get("filesize_approx")


class QualityOption:
    """One row of the quality menu.

    Attributes:
        label: Text shown to the user, e.g. "1080p (mp4, merged)".
        spec:  yt-dlp -f selector string that will be passed to download().
        size:  Approximate total size in bytes, or None when unknown.
    """

    def __init__(self, label, spec, size=None):
        self.label = label
        self.spec = spec
        self.size = size


def _best_audio(formats):
    """Highest-bitrate audio-only format in a format list, or None."""
    candidates = [
        f
        for f in formats
        if f.get("vcodec") == "none"
        and f.get("acodec") not in (None, "none")
    ]
    if not candidates:
        return None
    return max(
        candidates, key=lambda f: (f.get("abr") or 0, f.get("tbr") or 0)
    )


def build_video_options(info, ff_ok):
    """Build the quality menu for a single fully-probed video.

    YouTube usually serves video and audio as separate streams, so most rows
    pair one video stream with the best audio stream and need ffmpeg to be
    merged. When ffmpeg is missing, only combined (progressive) streams are
    offered.

    The resulting specs use exact format ids, which are only valid for *this*
    video -- use build_generic_options() for playlists instead.
    """
    formats = info.get("formats") or []
    audio = _best_audio(formats)
    audio_size = _fmt_size(audio) if audio else None

    # Keep the single best format per resolution height, preferring mp4
    # (player compatibility) then higher bitrate. Ties broken by tbr score.
    by_height = {}
    for f in formats:
        height = f.get("height")
        if not height or f.get("vcodec") in (None, "none"):
            continue
        progressive = f.get("acodec") not in (None, "none")
        # Without ffmpeg, video-only streams cannot be merged -> skip them.
        if not ff_ok and not progressive:
            continue
        score = (
            (1 if f.get("ext") == "mp4" else 0),
            (1 if progressive else 0),
            f.get("tbr") or 0,
        )
        current = by_height.get(height)
        if current is None or score > current[0]:
            by_height[height] = (score, f)

    options = []
    for height in sorted(by_height, reverse=True):
        _, vf = by_height[height]
        ext = vf.get("ext") or "?"
        if ff_ok and audio is not None and vf.get("acodec") in (None, "none"):
            # Video-only stream: download it plus best audio, then merge.
            label = f"{height}p ({ext}, merged)"
            size = (_fmt_size(vf) or 0) + (audio_size or 0)
            spec = f"{vf['format_id']}+{audio['format_id']}"
        else:
            label = f"{height}p ({ext})"
            size = _fmt_size(vf)
            spec = vf["format_id"]
        options.append(QualityOption(label, spec, size))

    if ff_ok:
        options.insert(0, QualityOption("Best available video+audio", _BEST_SPEC))
    options.append(QualityOption("Audio only (%s)" % (audio["ext"] if audio else "best"), "ba/b", audio_size))
    return options


def has_video_options(options):
    """True if any option produces video rather than audio-only output."""
    return any(not o.spec.startswith("ba/") for o in options)


def build_generic_options(ff_ok):
    """Build a resolution-capped quality menu usable for any video.

    Unlike build_video_options(), these specs don't reference exact format
    ids -- yt-dlp resolves "best stream up to height H" independently for
    every video at download time, which is what makes them suitable for
    whole playlists where each entry has different formats.
    """
    heights = [2160, 1440, 1080, 720, 480, 360]
    options = []
    for h in heights:
        if ff_ok:
            spec = f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/bv*[height<={h}]+ba/b[height<={h}]"
        else:
            spec = f"b[height<={h}]"
        options.append(QualityOption(f"Up to {h}p", spec))
    if ff_ok:
        options.insert(0, QualityOption("Best available for each video", _BEST_SPEC))
    options.append(QualityOption("Audio only", "ba/b"))
    return options


def download(url, dest, spec, progress_cb=None, console=True):
    """Download a single video into `dest` using the given format spec.

    Filenames follow "<title>.<ext>" and existing completed files are never
    re-downloaded.

    progress_cb: optional callable invoked with raw yt-dlp progress dicts
        (used by the web UI); exceptions raised by it are swallowed.
    console: when False, suppress the terminal one-line progress rendering
        (the web UI passes callbacks instead).

    Returns the absolute path of the final file (after any merging), or
    None if yt-dlp did not report one.
    """
    dest = os.path.abspath(os.path.expanduser(dest))
    outtmpl = os.path.join(dest, "%(title)s.%(ext)s")

    result = {"path": None}

    def hook(d):
        # Progress callback: redraw a single terminal line while downloading.
        if progress_cb is not None:
            try:
                progress_cb(d)
            except Exception:
                pass  # A broken callback must never kill a download.
        if not console:
            return
        status = d.get("status")
        if status == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate")
            done = d.get("downloaded_bytes", 0)
            pct = f"{done / total * 100:5.1f}%" if total else " --.--%"
            speed = d.get("speed")
            speed_s = f"{human_size(speed)}/s" if speed else "--"
            eta = d.get("eta")
            eta_s = human_duration(eta) if eta else "--"
            fragment_note = " (frag)" if d.get("fragment_index") is not None else ""
            line = (
                f"\r  {pct} of {human_size(total)} at {speed_s} ETA {eta_s}{fragment_note}   "
            )
            sys.stdout.write(line)
            sys.stdout.flush()
        elif status == "finished":
            # Wipe the progress line before printing the "Done." message.
            sys.stdout.write("\r" + " " * 79 + "\r")
            sys.stdout.flush()

    def pp_hook(d):
        # Fires after post-processing (e.g. merge); captures the final path.
        if d.get("status") == "finished":
            infos = d.get("info_dict") or {}
            path = infos.get("filepath") or infos.get("_filename")
            if path:
                result["path"] = path

    opts = {
        **_common_opts(),
        "format": spec,
        "outtmpl": outtmpl,
        "progress_hooks": [hook],
        "postprocessor_hooks": [pp_hook],
        # Container used when joining separate video+audio streams.
        "merge_output_format": "mp4",
        # Safety net: we always pass a single-video URL ourselves.
        "noplaylist": True,
    }

    with yt_dlp.YoutubeDL(opts) as ydl:
        ydl.download([url])
    return result["path"]
