"""Interactive terminal prompts: quality menu and playlist selection."""

import re
import sys

from .downloader import human_size


def ask(prompt):
    """Prompt once and return the stripped answer; exits cleanly on EOF."""
    try:
        return input(prompt).strip()
    except EOFError:
        print()
        sys.exit(1)


def ask_url():
    """Prompt until a non-empty URL is entered; 'q' cancels the program."""
    while True:
        raw = ask("URL: ")
        if raw.lower() in ("q", "quit", "exit"):
            print("Cancelled.")
            sys.exit(0)
        if raw:
            return raw
        print("  A URL is required.")


def ask_dest(default):
    """Prompt for the destination directory; empty input accepts `default`.

    Tolerates surrounding quotes and trailing spaces from pasted paths.
    """
    raw = ask(f"Destination [{default}]: ")
    return raw.strip().strip('"').strip("'") or default


def choose_quality(options):
    """Show numbered QualityOptions and return the chosen one.

    Empty input selects the first option (the recommended default). Re-prompts
    until a valid number is entered.
    """
    print("\nAvailable qualities:")
    for i, opt in enumerate(options, 1):
        size = f" ~{human_size(opt.size)}" if opt.size else ""
        print(f"  {i:>2}) {opt.label}{size}")
    while True:
        raw = ask("Choose quality [1]: ")
        if raw == "":
            return options[0]
        if raw.isdigit() and 1 <= int(raw) <= len(options):
            return options[int(raw) - 1]
        print("  Invalid choice, enter a number from the list.")


def match_quality(options, query):
    """Match a --quality CLI value against the menu; None if no match.

    Accepted: "best", "audio", or a height like "1080" / "1080p". Heights
    work for both menus ("240p (mp4, merged)" and "Up to 1080p").
    """
    q = str(query).strip().lower()
    if q == "best":
        for opt in options:
            if opt.label.lower().startswith("best"):
                return opt
        return None
    if q in ("audio", "a"):
        for opt in options:
            if opt.label.lower().startswith("audio"):
                return opt
        return None
    height = q.rstrip("p")
    # \b stops "80" from matching inside "1080p".
    pattern = re.compile(rf"\b{re.escape(height)}p\b")
    for opt in options:
        if pattern.search(opt.label.lower()):
            return opt
    return None


def parse_selection(raw, count):
    """Parse a playlist selection expression into 0-based indexes.

    Accepted syntax: "a"/"all" for everything, single numbers, and inclusive
    ranges, in any comma/space-separated combination -- e.g. "1,3,5-8".
    Out-of-range numbers are ignored; unparseable tokens raise ValueError.
    """
    indexes = set()
    tokens = re.split(r"[,\s]+", raw.strip().lower())
    for token in tokens:
        if not token:
            continue
        if token in ("all", "a"):
            return list(range(count))
        match = re.fullmatch(r"(\d+)-(\d+)", token)
        if match:
            lo, hi = sorted((int(match.group(1)), int(match.group(2))))
            for i in range(lo, hi + 1):
                if 1 <= i <= count:
                    indexes.add(i - 1)
        elif token.isdigit():
            i = int(token)
            if 1 <= i <= count:
                indexes.add(i - 1)
        else:
            raise ValueError(f"Cannot understand '{token}'")
    return sorted(indexes)


def select_playlist(entries):
    """Ask which playlist entries to download and return the chosen subset.

    Loops until the user enters a valid selection, 'q' (returns []) or 'a'
    (returns everything).
    """
    print("\nEnter 'a' to download all, or pick items by number/range (e.g. 1,3,5-8). 'q' cancels.")
    while True:
        raw = ask("> ")
        if raw.lower() in ("q", "quit", "exit"):
            return []
        try:
            indexes = parse_selection(raw, len(entries))
        except ValueError as err:
            print(f"  {err}")
            continue
        if not indexes and raw.lower() != "a":
            print("  Nothing selected.")
            continue
        return [entries[i] for i in indexes]
