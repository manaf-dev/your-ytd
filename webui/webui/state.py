"""Reflex state and background worker glue for the web UI.

The UI never blocks on downloads: yt-dlp runs in a thread pool and writes
progress into a module-level registry, while a Reflex background task polls
that registry and streams updates into state for the frontend to render.
"""

import asyncio
import itertools
import json
import os
import pathlib
import threading
from concurrent.futures import ThreadPoolExecutor

import reflex as rx
from pydantic import BaseModel

from ytdl import downloader

# Separate pools so a running download never blocks URL probing.
_PROBE_POOL = ThreadPoolExecutor(max_workers=2, thread_name_prefix="probe")
_DL_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="download")

# Job registry shared between worker threads and the polling event.
_LOCK = threading.Lock()
_REGISTRY: dict[int, dict] = {}
_ORDER: list[int] = []
_IDS = itertools.count(1)

# Remembers the last chosen destination across restarts.
SETTINGS_FILE = pathlib.Path.home() / ".config" / "yt-downloader" / "settings.json"


def _load_last_dest() -> str:
    try:
        return json.loads(SETTINGS_FILE.read_text()).get("last_dest") or ""
    except Exception:
        return ""


def _save_last_dest(path: str):
    # Cosmetic convenience; never let it break a download session.
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_FILE.write_text(json.dumps({"last_dest": path}))
    except Exception:
        pass


def _validate_folder_name(name: str):
    """Raise ValueError with a user-facing message if the name is unusable."""
    if not name:
        raise ValueError("Enter a folder name first.")
    if "/" in name or "\\" in name or "\0" in name:
        raise ValueError("Folder names cannot contain slashes.")


class PlaylistItem(BaseModel):
    """One row of the playlist checklist."""

    idx: int
    title: str
    duration: str
    checked: bool


class Job(BaseModel):
    """One row of the downloads panel."""

    jid: int
    title: str
    pct: int  # whole percent; rx.progress expects an int
    speed: str
    eta: str
    status: str  # queued | downloading | processing | done | failed
    detail: str  # final file path, or error message on failure


def _quality_label(opt) -> str:
    """Menu label with an approximate size suffix when known."""
    size = f" · ~{downloader.human_size(opt.size)}" if opt.size else ""
    return f"{opt.label}{size}"


def _run_job(jid: int, url: str, dest: str, spec: str):
    """Worker body: download one video, writing status into _REGISTRY."""
    with _LOCK:
        rec = _REGISTRY[jid]
        rec["status"] = "downloading"

    def cb(d):
        status = d.get("status")
        with _LOCK:
            if status == "downloading":
                total = d.get("total_bytes") or d.get("total_bytes_estimate")
                done = d.get("downloaded_bytes", 0)
                if total:
                    rec["pct"] = round(done / total * 100)
                speed = d.get("speed")
                rec["speed"] = f"{downloader.human_size(speed)}/s" if speed else "--"
                eta = d.get("eta")
                rec["eta"] = downloader.human_duration(eta) if eta else "--"
            elif status == "finished":
                # Streams fetched; merging / post-processing may still run.
                rec["status"] = "processing"
                rec["speed"] = "--"
                rec["eta"] = "--"

    try:
        path = downloader.download(url, dest, spec, progress_cb=cb, console=False)
        with _LOCK:
            rec["status"] = "done"
            rec["pct"] = 100
            rec["detail"] = path or ""
    except Exception as err:
        with _LOCK:
            rec["status"] = "failed"
            rec["detail"] = str(err)[:300]


class DownloaderState(rx.State):
    """All UI state plus the events driving probe/selection/downloads."""

    # Step 1 inputs
    url_input: str = ""
    dest_input: str = "~/Downloads"

    # Fetch status + error surface
    probing: bool = False
    error: str = ""

    # Step 2 review data
    loaded: bool = False
    kind: str = ""  # "video" | "playlist"
    video_title: str = ""
    video_meta: str = ""
    thumb: str = ""
    pl_title: str = ""
    items: list[PlaylistItem] = []
    quality_labels: list[str] = []
    quality_specs: list[str] = []
    quality_idx: int = 0

    # Step 3 downloads
    jobs: list[Job] = []
    downloading: bool = False
    hidden: list[int] = []  # jids removed via "Clear finished"

    # Folder browser dialog
    browser_open: bool = False
    browser_path: str = ""
    browser_dirs: list[str] = []
    browser_error: str = ""
    show_new_folder: bool = False
    new_folder_name: str = ""

    # Backend-only caches (never serialized to the browser).
    _entries: list[dict] = []
    _single: dict = {}

    @rx.var
    def selected_count(self) -> int:
        return sum(1 for item in self.items if item.checked)

    @rx.var
    def all_checked(self) -> bool:
        return bool(self.items) and all(item.checked for item in self.items)

    @rx.event
    def set_url(self, value: str):
        self.url_input = value

    @rx.event
    def set_dest(self, value: str):
        self.dest_input = value

    @rx.event
    def set_quality(self, label: str):
        if label in self.quality_labels:
            self.quality_idx = self.quality_labels.index(label)

    @rx.event
    def toggle_item(self, idx: int):
        self.items = [
            item.model_copy(update={"checked": not item.checked})
            if item.idx == idx
            else item
            for item in self.items
        ]

    @rx.event
    def toggle_all(self, checked: bool):
        self.items = [
            item.model_copy(update={"checked": checked}) for item in self.items
        ]

    @rx.event
    def reverse_items(self):
        """Flip playlist order (YouTube lists are often newest-first)."""
        self.items = list(reversed(self.items))

    @rx.event(background=True)
    async def fetch_info(self):
        async with self:
            url = self.url_input.strip()
            if not url:
                self.error = "Paste a YouTube URL first."
                yield
                return
            self.probing = True
            self.error = ""
            self.loaded = False
            yield

        loop = asyncio.get_running_loop()
        try:
            info = await loop.run_in_executor(_PROBE_POOL, downloader.probe, url)
        except Exception as err:
            async with self:
                self.probing = False
                self.error = f"Could not read that URL: {err}"
                yield
            return

        ff = downloader.has_ffmpeg()
        try:
            if downloader.is_playlist(info):
                entries = [e for e in (info.get("entries") or []) if e]
                if not entries:
                    raise RuntimeError("Playlist appears to be empty or private.")
                items = [
                    PlaylistItem(
                        idx=i,
                        title=e.get("title") or "(untitled)",
                        duration=(
                            downloader.human_duration(e.get("duration"))
                            if e.get("duration")
                            else "?"
                        ),
                        checked=True,
                    )
                    for i, e in enumerate(entries)
                ]
                opts = downloader.build_generic_options(ff)
                async with self:
                    self.kind = "playlist"
                    self.pl_title = info.get("title") or "Playlist"
                    self._entries = entries
                    self.items = items
                    self.quality_labels = [_quality_label(o) for o in opts]
                    self.quality_specs = [o.spec for o in opts]
                    self.quality_idx = 0
                    self.loaded = True
                    self.probing = False
                    yield
            else:
                opts = downloader.build_video_options(info, ff)
                uploader = info.get("uploader") or ""
                duration = (
                    downloader.human_duration(info.get("duration"))
                    if info.get("duration")
                    else ""
                )
                meta = " · ".join(part for part in (uploader, duration) if part)
                async with self:
                    self.kind = "video"
                    self.video_title = info.get("title") or "Video"
                    self.video_meta = meta
                    self.thumb = info.get("thumbnail") or ""
                    self._single = {
                        "url": downloader.video_url(info),
                        "title": info.get("title") or "video",
                    }
                    self.items = []
                    self.quality_labels = [_quality_label(o) for o in opts]
                    self.quality_specs = [o.spec for o in opts]
                    self.quality_idx = 0
                    self.loaded = True
                    self.probing = False
                    yield
        except Exception as err:
            async with self:
                self.probing = False
                self.error = f"Could not process that URL: {err}"
                yield

    @rx.event
    def reset_review(self):
        """Go back to step 1 without discarding the downloads panel."""
        self.loaded = False
        self.kind = ""
        self.error = ""
        self.url_input = ""

    @rx.event(background=True)
    async def start_download(self):
        pending: list[tuple[int, str]] = []
        async with self:
            if self.downloading or not self.loaded:
                yield
                return
            spec = self.quality_specs[self.quality_idx]
            dest = self.dest_input
            if self.kind == "video":
                picks = [(self._single.get("title") or "video", self._single.get("url"))]
            else:
                picks = [
                    (item.title, downloader.video_url(self._entries[item.idx]))
                    for item in self.items
                    if item.checked
                ]
            picks = [(title, url) for title, url in picks if url]
            if not picks:
                self.error = "Nothing selected."
                yield
                return

            new_jobs = []
            for title, url in picks:
                jid = next(_IDS)
                rec = {
                    "jid": jid,
                    "title": title,
                    "pct": 0,
                    "speed": "--",
                    "eta": "--",
                    "status": "queued",
                    "detail": "",
                }
                with _LOCK:
                    _REGISTRY[jid] = rec
                    _ORDER.append(jid)
                new_jobs.append(Job(**rec))
                pending.append((jid, url))
            self.jobs = self.jobs + new_jobs
            self.downloading = True
            self.error = ""
            yield

        batch_ids = [jid for jid, _ in pending]
        for jid, url in pending:
            _DL_POOL.submit(_run_job, jid, url, dest, spec)

        # Poll the registry until every job of this batch settles.
        while True:
            await asyncio.sleep(0.4)
            with _LOCK:
                rows = [dict(_REGISTRY[jid]) for jid in _ORDER if jid in _REGISTRY]
                batch_done = all(
                    _REGISTRY[jid]["status"] in ("done", "failed")
                    for jid in batch_ids
                )
            async with self:
                hidden = set(self.hidden)
                self.jobs = [Job(**row) for row in rows if row["jid"] not in hidden]
                if batch_done:
                    self.downloading = False
                yield
            if batch_done:
                break

    @rx.event
    def clear_finished(self):
        finished = {j.jid for j in self.jobs if j.status in ("done", "failed")}
        self.hidden = self.hidden + sorted(finished)
        self.jobs = [j for j in self.jobs if j.jid not in finished]

    # --- Folder browser ---------------------------------------------------

    def _list_dir(self, path: str):
        """Populate the dialog listing for `path` (plain helper, not an event)."""
        try:
            dirs = sorted(
                (
                    name
                    for name in os.listdir(path)
                    if not name.startswith(".")
                    and os.path.isdir(os.path.join(path, name))
                ),
                key=str.lower,
            )
            self.browser_path = path
            self.browser_dirs = dirs
            self.browser_error = ""
        except OSError as err:
            self.browser_error = str(err)

    @rx.event
    def open_browser(self):
        start = self.dest_input or "~/Downloads"
        path = os.path.abspath(os.path.expanduser(start))
        if not os.path.isdir(path):
            path = os.path.expanduser("~")
        self.show_new_folder = False
        self.new_folder_name = ""
        self._list_dir(path)
        self.browser_open = True

    @rx.event
    def set_browser_open(self, is_open: bool):
        self.browser_open = is_open

    @rx.event
    def browse_child(self, name: str):
        self._list_dir(os.path.join(self.browser_path, name))

    @rx.event
    def browse_up(self):
        parent = os.path.dirname(self.browser_path.rstrip("/")) or "/"
        self._list_dir(parent)

    @rx.event
    def browse_home(self):
        self._list_dir(os.path.expanduser("~"))

    @rx.event
    def browse_downloads(self):
        self._list_dir(os.path.join(os.path.expanduser("~"), "Downloads"))

    @rx.event
    def show_new_folder_form(self):
        self.show_new_folder = True

    @rx.event
    def hide_new_folder_form(self):
        self.show_new_folder = False
        self.new_folder_name = ""

    @rx.event
    def choose_folder(self):
        self.dest_input = self.browser_path
        _save_last_dest(self.browser_path)
        self.browser_open = False

    @rx.event
    def set_new_folder_name(self, value: str):
        self.new_folder_name = value

    @rx.event
    def create_subfolder(self):
        """Create a folder inside the browsed path and enter it."""
        name = self.new_folder_name.strip()
        try:
            _validate_folder_name(name)
            target = os.path.join(self.browser_path, name)
            os.makedirs(target, exist_ok=True)
        except (ValueError, OSError) as err:
            self.browser_error = str(err)
            return
        self.new_folder_name = ""
        self.show_new_folder = False
        self._list_dir(target)

    @rx.event
    def apply_saved_dest(self):
        """on_load hook: restore the last used destination for this session."""
        saved = _load_last_dest()
        if saved:
            self.dest_input = saved
