#!/usr/bin/env python3
"""Combine all Free-TV country playlists (BY, UA, RU) into one M3U8.

This deliberately does not filter regional channels, radio, stream protocols,
quality variants, or duplicate entries. It preserves all channel entries
published in the three upstream country playlists and assigns a country group.
"""

from __future__ import annotations

import re
import sys
import time
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[2]
OUTPUT = ROOT / "playlist.m3u8"

SOURCES = [
    (
        "BY",
        "Беларусь",
        "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_belarus.m3u8",
    ),
    (
        "UA",
        "Украина",
        "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_ukraine.m3u8",
    ),
    (
        "RU",
        "Россия",
        "https://raw.githubusercontent.com/Free-TV/IPTV/master/playlists/playlist_russia.m3u8",
    ),
]


def download_text(url: str, attempts: int = 3) -> str:
    last_error: Exception | None = None
    for attempt in range(1, attempts + 1):
        try:
            request = Request(
                url,
                headers={
                    "User-Agent": "Mozilla/5.0 (compatible; IPTV-Playlist-Builder/1.0)",
                    "Accept": "application/vnd.apple.mpegurl, audio/mpegurl, */*",
                },
            )
            with urlopen(request, timeout=90) as response:
                charset = response.headers.get_content_charset() or "utf-8"
                return response.read().decode(charset, errors="replace").lstrip("\ufeff")
        except (HTTPError, URLError, TimeoutError, OSError) as exc:
            last_error = exc
            print(f"  Download attempt {attempt}/{attempts} failed: {exc}")
            if attempt < attempts:
                time.sleep(attempt * 3)
    raise RuntimeError(f"Could not download {url}: {last_error}")


def parse_playlist(text: str, country: str) -> tuple[str, list[list[str]]]:
    lines = [line.strip() for line in text.lstrip("\ufeff").splitlines() if line.strip()]
    header = next((line for line in lines if line.startswith("#EXTM3U")), None)
    if header is None:
        raise ValueError(f"{country}: source does not contain #EXTM3U header")

    entries: list[list[str]] = []
    current: list[str] = []
    for line in lines:
        if line.startswith("#EXTINF:"):
            if current:
                entries.append(current)
            current = [line]
        elif current:
            current.append(line)

    if current:
        entries.append(current)

    if not entries:
        raise ValueError(f"{country}: source contains no #EXTINF channel entries")
    return header, entries


def get_quoted_attribute(line: str, attribute: str) -> str:
    match = re.search(
        rf'(?<![\w-]){re.escape(attribute)}="([^"]*)"',
        line,
        flags=re.IGNORECASE,
    )
    return match.group(1).strip() if match else ""


def set_attribute(line: str, attribute: str, value: str) -> str:
    pattern = re.compile(
        rf'(?<![\w-]){re.escape(attribute)}="[^"]*"',
        flags=re.IGNORECASE,
    )
    replacement = f'{attribute}="{value}"'
    if pattern.search(line):
        return pattern.sub(replacement, line, count=1)

    before_comma, comma, after_comma = line.partition(",")
    if not comma:
        raise ValueError(f"Malformed #EXTINF entry (missing comma): {line}")
    return f"{before_comma} {replacement}{comma}{after_comma}"


def source_epg_urls(header: str) -> list[str]:
    raw = get_quoted_attribute(header, "x-tvg-url")
    if not raw:
        return []
    # Free-TV normally stores the EPG URLs as a comma-separated attribute.
    return [item.strip() for item in raw.split(",") if item.strip()]


def main() -> None:
    all_entries: list[list[str]] = []
    epg_urls: list[str] = []
    seen_epg: set[str] = set()
    total_entries = 0

    # Download and parse all three sources before touching the output file.
    # If any source fails, the previous playlist remains intact.
    for code, group, url in SOURCES:
        print(f"\nDownloading {group} ({code})...")
        content = download_text(url)
        header, entries = parse_playlist(content, group)

        for epg_url in source_epg_urls(header):
            if epg_url not in seen_epg:
                seen_epg.add(epg_url)
                epg_urls.append(epg_url)

        prepared_entries: list[list[str]] = []
        malformed = 0
        for entry in entries:
            # Keep all upstream channels, including regional, radio, different
            # quality variants and non-HLS links. Only discard malformed
            # records that have no stream URL at all.
            stream_lines = [line for line in entry[1:] if not line.startswith("#")]
            if not stream_lines:
                malformed += 1
                continue

            extinf = set_attribute(entry[0], "tvg-country", code)
            extinf = set_attribute(extinf, "group-title", group)
            prepared_entries.append([extinf, *entry[1:]])

        if not prepared_entries:
            raise RuntimeError(f"{group}: no usable channel entries; output not changed")

        print(f"  Found: {len(entries)}; included: {len(prepared_entries)}; malformed skipped: {malformed}")
        total_entries += len(prepared_entries)
        all_entries.extend(prepared_entries)

    if total_entries == 0:
        raise RuntimeError("Combined playlist is empty; output not changed")

    header = "#EXTM3U"
    if epg_urls:
        header += ' x-tvg-url="' + ", ".join(epg_urls) + '"'

    output_lines = [header]
    for entry in all_entries:
        output_lines.extend(entry)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    temporary_output = OUTPUT.with_suffix(OUTPUT.suffix + ".tmp")
    temporary_output.write_text("\n".join(output_lines) + "\n", encoding="utf-8")
    temporary_output.replace(OUTPUT)

    print("\n=== BUILD SUMMARY ===")
    print(f"Belarus (BY): included in group 'Беларусь'")
    print(f"Ukraine (UA): included in group 'Украина'")
    print(f"Russia (RU): included in group 'Россия'")
    print(f"Total channel entries: {total_entries}")
    print(f"Output: {OUTPUT}")
    print("No regional/radio/protocol/quality filters were applied.")


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise
