"""Web UI layout for the YouTube downloader (Reflex page + components)."""

import reflex as rx

from .state import DownloaderState as Dl

_TRUNC = {
    "overflow": "hidden",
    "text_overflow": "ellipsis",
    "white_space": "nowrap",
}


def header() -> rx.Component:
    return rx.hstack(
        rx.icon("play", size=30, color="red"),
        rx.vstack(
            rx.heading("your-ytd", size="6"),
            rx.text("youtube downloader · powered by yt-dlp", size="1", color_scheme="gray"),
            spacing="0",
            align_items="start",
        ),
        rx.spacer(),
        rx.badge("v2 preview", variant="soft", color_scheme="violet"),
        align_items="center",
        width="100%",
    )


def error_box() -> rx.Component:
    return rx.cond(
        Dl.error != "",
        rx.hstack(
            rx.icon("circle_alert", size=16, color="red"),
            rx.text(Dl.error, size="2", color_scheme="red"),
            spacing="2",
            align_items="center",
        ),
    )


def link_card() -> rx.Component:
    """Step 1: URL input with fetch button."""
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("link", size=18),
                rx.text("Step 1 · Paste a link", size="3", weight="bold"),
                rx.spacer(),
                error_box(),
                align_items="center",
                width="100%",
            ),
            rx.form(
                rx.hstack(
                    rx.input(
                        placeholder="https://www.youtube.com/watch?v=…",
                        value=Dl.url_input,
                        on_change=Dl.set_url,
                        size="3",
                        flex="1",
                    ),
                    rx.button(
                        rx.cond(
                            Dl.probing,
                            rx.fragment(rx.spinner(size="2"), "Fetching…"),
                            rx.fragment(rx.icon("search", size=16), "Fetch"),
                        ),
                        type="submit",
                        size="3",
                        disabled=Dl.probing,
                    ),
                    spacing="3",
                    width="100%",
                    align_items="center",
                ),
                on_submit=Dl.fetch_info,
            ),
            spacing="3",
        ),
        width="100%",
    )


def media_header() -> rx.Component:
    """Thumbnail+title for a video, or title+controls for a playlist."""
    return rx.match(
        Dl.kind,
        (
            "video",
            rx.hstack(
                rx.cond(
                    Dl.thumb != "",
                    rx.image(
                        src=Dl.thumb,
                        border_radius="12px",
                        width="190px",
                        height="107px",
                        object_fit="cover",
                        flex_shrink="0",
                    ),
                ),
                rx.vstack(
                    rx.heading(Dl.video_title, size="4"),
                    rx.text(Dl.video_meta, size="2", color_scheme="gray"),
                    spacing="1",
                    align_items="start",
                ),
                spacing="4",
                align_items="center",
                width="100%",
            ),
        ),
        (
            "playlist",
            rx.vstack(
                rx.hstack(
                    rx.icon("list_music", size=20),
                    rx.heading(Dl.pl_title, size="4"),
                    rx.badge(f"{Dl.items.length()} videos", variant="soft", color_scheme="gray"),
                    rx.spacer(),
                    rx.button(
                        rx.icon("arrow_down_up", size=15),
                        "Reverse",
                        variant="soft",
                        size="1",
                        on_click=Dl.reverse_items,
                    ),
                    rx.switch(
                        "All",
                        checked=Dl.all_checked,
                        on_change=Dl.toggle_all,
                        size="1",
                    ),
                    align_items="center",
                    width="100%",
                ),
                rx.text(
                    Dl.selected_count.to_string(),
                    "/",
                    Dl.items.length().to_string(),
                    " selected",
                    size="1",
                    color_scheme="gray",
                ),
                spacing="1",
                width="100%",
            ),
        ),
        rx.fragment(),
    )


def playlist_list() -> rx.Component:
    """Scrollable checklist, playlists only."""
    return rx.cond(
        (Dl.kind == "playlist") & (Dl.items.length() > 0),
        rx.box(
            rx.vstack(
                rx.foreach(
                    Dl.items,
                    lambda item: rx.hstack(
                        rx.checkbox(
                            checked=item.checked,
                            on_change=lambda checked: Dl.toggle_item(item.idx),
                        ),
                        rx.text(f"{item.idx + 1}.", size="2", color_scheme="gray", flex_shrink="0"),
                        rx.text(item.title, size="2", style=_TRUNC, flex="1"),
                        rx.badge(item.duration, variant="soft", color_scheme="gray", flex_shrink="0"),
                        spacing="3",
                        align_items="center",
                        width="100%",
                        padding_y="1",
                    ),
                ),
                spacing="0",
                width="100%",
            ),
            max_height="300px",
            overflow_y="auto",
            width="100%",
            border_radius="8px",
            padding="2",
        ),
    )


def quality_row() -> rx.Component:
    return rx.hstack(
        rx.icon("settings", size=18),
        rx.text("Quality", size="2", weight="medium"),
        rx.select(
            items=Dl.quality_labels,
            value=Dl.quality_labels[Dl.quality_idx],
            on_change=Dl.set_quality,
            size="2",
        ),
        rx.spacer(),
        spacing="3",
        align_items="center",
        width="100%",
    )


def start_row() -> rx.Component:
    return rx.hstack(
        rx.icon("folder", size=18),
        rx.input(
            value=Dl.dest_input,
            on_change=Dl.set_dest,
            placeholder="Destination directory",
            size="2",
            flex="1",
        ),
        rx.button(
            rx.icon("folder_open", size=16),
            "Browse",
            variant="soft",
            size="2",
            on_click=Dl.open_browser,
        ),
        rx.button(
            rx.icon("download", size=16),
            "Start download",
            on_click=Dl.start_download,
            disabled=Dl.downloading
            | ((Dl.kind == "playlist") & (Dl.selected_count == 0)),
            size="3",
        ),
        spacing="3",
        align_items="center",
        width="100%",
    )


def review_panel() -> rx.Component:
    """Step 2: everything the user reviews before starting downloads."""
    return rx.cond(
        Dl.loaded,
        rx.card(
            rx.vstack(
                rx.hstack(
                    rx.text("Step 2 · Review & choose", size="3", weight="bold"),
                    rx.spacer(),
                    rx.button(
                        "New link",
                        variant="soft",
                        size="1",
                        on_click=Dl.reset_review,
                    ),
                    align_items="center",
                    width="100%",
                ),
                media_header(),
                playlist_list(),
                quality_row(),
                start_row(),
                spacing="4",
            ),
            width="100%",
        ),
    )


def status_icon(status) -> rx.Component:
    return rx.match(
        status,
        ("queued", rx.icon("clock", size=18)),
        ("downloading", rx.spinner(size="2")),
        ("processing", rx.spinner(size="2")),
        ("done", rx.icon("circle_check", size=18, color="green")),
        ("failed", rx.icon("circle_x", size=18, color="red")),
        rx.icon("circle_help", size=18),
    )


def status_badge(job) -> rx.Component:
    return rx.match(
        job.status,
        ("queued", rx.badge("Queued", variant="soft", color_scheme="gray")),
        ("downloading", rx.badge(job.pct.to_string() + "%", variant="soft")),
        ("processing", rx.badge("Merging", variant="soft", color_scheme="orange")),
        ("done", rx.badge("Done", variant="soft", color_scheme="green")),
        ("failed", rx.badge("Failed", variant="soft", color_scheme="red")),
        rx.badge("…"),
    )


def job_row(job) -> rx.Component:
    active = (job.status == "downloading") | (job.status == "processing")
    return rx.vstack(
        rx.hstack(
            status_icon(job.status),
            rx.text(job.title, size="2", weight="medium", style=_TRUNC, flex="1"),
            status_badge(job),
            spacing="3",
            align_items="center",
            width="100%",
        ),
        rx.cond(
            active,
            rx.hstack(
                rx.progress(value=job.pct, flex="1"),
                rx.text(
                    job.pct.to_string()
                    + "% · "
                    + job.speed
                    + " · ETA "
                    + job.eta,
                    size="1",
                    color_scheme="gray",
                    flex_shrink="0",
                ),
                spacing="3",
                align_items="center",
                width="100%",
            ),
        ),
        rx.cond(
            job.detail != "",
            rx.text(job.detail, size="1", color_scheme="gray", style=_TRUNC, width="100%"),
        ),
        spacing="1",
        padding_y="2",
        width="100%",
    )


def downloads_card() -> rx.Component:
    """Step 3: live downloads panel."""
    return rx.card(
        rx.vstack(
            rx.hstack(
                rx.icon("history", size=18),
                rx.text("Downloads", size="3", weight="bold"),
                rx.badge(Dl.jobs.length().to_string(), variant="soft", color_scheme="gray"),
                rx.cond(Dl.downloading, rx.badge("working…", variant="soft", color_scheme="violet")),
                rx.spacer(),
                rx.button(
                    "Clear finished",
                    variant="soft",
                    size="1",
                    on_click=Dl.clear_finished,
                ),
                align_items="center",
                width="100%",
            ),
            rx.cond(
                Dl.jobs.length() > 0,
                rx.vstack(
                    rx.foreach(Dl.jobs, job_row),
                    spacing="0",
                    width="100%",
                ),
                rx.text("No downloads yet.", size="2", color_scheme="gray", padding_y="4"),
            ),
            spacing="3",
        ),
        width="100%",
    )


def folder_dialog() -> rx.Component:
    """Server-side directory picker: navigate folders, pick one."""
    return rx.dialog.root(
        rx.dialog.content(
            rx.vstack(
                rx.hstack(
                    rx.icon("folder_open", size=20),
                    rx.dialog.title("Choose destination folder"),
                    spacing="2",
                    align_items="center",
                ),
                rx.hstack(
                    rx.button(
                        rx.icon("house", size=15), "Home",
                        variant="soft", size="1", on_click=Dl.browse_home,
                    ),
                    rx.button(
                        rx.icon("download", size=15), "Downloads",
                        variant="soft", size="1", on_click=Dl.browse_downloads,
                    ),
                    rx.button(
                        rx.icon("arrow_up", size=15), "Up",
                        variant="soft", size="1", on_click=Dl.browse_up,
                    ),
                    rx.spacer(),
                    rx.badge(
                        Dl.browser_dirs.length().to_string() + " folders",
                        variant="soft", color_scheme="gray",
                    ),
                    spacing="2",
                    align_items="center",
                    width="100%",
                ),
                rx.input(
                    value=Dl.browser_path,
                    read_only=True,
                    size="2",
                    width="100%",
                    style={"font_family": "monospace"},
                ),
                error_box(),
                rx.cond(
                    Dl.browser_dirs.length() > 0,
                    rx.box(
                        rx.vstack(
                            rx.foreach(
                                Dl.browser_dirs,
                                lambda name: rx.hstack(
                                    rx.icon("folder", size=16, color="violet"),
                                    rx.text(name, size="2"),
                                    spacing="3",
                                    align_items="center",
                                    width="100%",
                                    padding="6px 10px",
                                    border_radius="6px",
                                    cursor="pointer",
                                    _hover={"background_color": rx.color("slate", 4)},
                                    on_click=lambda: Dl.browse_child(name),
                                ),
                            ),
                            spacing="0",
                            width="100%",
                        ),
                        max_height="320px",
                        overflow_y="auto",
                        width="100%",
                        border_radius="8px",
                        margin_top="4px",
                    ),
                    rx.text(
                        "No subfolders here.",
                        size="2",
                        color_scheme="gray",
                        padding_y="4",
                    ),
                ),
                rx.cond(
                    Dl.show_new_folder,
                    rx.form(
                        rx.hstack(
                            rx.input(
                                placeholder="New folder name",
                                value=Dl.new_folder_name,
                                on_change=Dl.set_new_folder_name,
                                size="1",
                                flex="1",
                                auto_focus=True,
                            ),
                            rx.button(
                                rx.icon("folder_plus", size=15),
                                "Create",
                                size="1",
                                type="submit",
                                disabled=(Dl.new_folder_name == ""),
                            ),
                            rx.icon_button(
                                rx.icon("x", size=14),
                                variant="soft",
                                size="1",
                                on_click=Dl.hide_new_folder_form,
                                type="button",
                            ),
                            spacing="2",
                            align_items="center",
                            width="100%",
                        ),
                        on_submit=Dl.create_subfolder,
                    ),
                    rx.button(
                        rx.icon("folder_plus", size=15),
                        "New folder",
                        variant="soft",
                        size="1",
                        on_click=Dl.show_new_folder_form,
                    ),
                ),
                rx.hstack(
                    rx.spacer(),
                    rx.dialog.close(
                        rx.button("Cancel", variant="soft", size="2"),
                    ),
                    rx.button(
                        rx.icon("check", size=15),
                        "Use this folder",
                        size="2",
                        on_click=Dl.choose_folder,
                    ),
                    spacing="2",
                    align_items="center",
                    width="100%",
                ),
                spacing="3",
            ),
            max_width="560px",
            style={"width": "92vw"},
        ),
        open=Dl.browser_open,
        on_open_change=Dl.set_browser_open,
    )


def index() -> rx.Component:
    return rx.box(
        rx.container(
            rx.vstack(
                header(),
                link_card(),
                review_panel(),
                downloads_card(),
                spacing="5",
                padding_y="8",
            ),
        ),
        folder_dialog(),
        min_height="100vh",
    )


app = rx.App()
app.add_page(
    index,
    route="/",
    title="your-ytd — YouTube Downloader",
    on_load=Dl.apply_saved_dest,
)
