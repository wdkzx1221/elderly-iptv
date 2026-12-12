#!/usr/bin/env python3
"""Fetch, filter (IPv4-only, no shopping/gaming/kids), latency-test, and curate ~200 IPTV channels."""

import os
import re
import time
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

SOURCE_URLS = [
    "https://guovin.github.io/iptv-api/result.m3u",
]
EPG_URL = "https://guovin.github.io/iptv-api/epg.gz"
OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "elderly_ipv4_200.m3u")

SHOPPING_KW = [
    "购物", "商城", "优选", "聚划算", "家有", "好享", "风尚",
    "快乐购", "优购物", "央广购物", "环球购物", "爱上购物", "时尚购物",
]
SKIP_GROUPS = {"🕘️更新时间", "🎮游戏频道", "🪁动画频道"}
PRIORITY_GROUPS = [
    "📺央视频道", "📡卫视频道", "🏛经典剧场", "🎬电影频道",
    "💰央视付费频道", "🏀体育频道", "🎵音乐频道", "🌊港·澳·台",
]


def fetch_m3u(url: str) -> list[str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
    return [line.strip() for line in text.splitlines() if line.strip()]


def check_stream(item):
    idx, group, name, ext, url = item
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            if resp.status in (200, 206, 301, 302):
                chunk = resp.read(256)
                if len(chunk) > 0:
                    return (idx, group, name, ext, url, time.monotonic() - t0, True)
    except Exception:
        pass
    return (idx, group, name, ext, url, 99.0, False)


def main():
    all_lines = []
    for src in SOURCE_URLS:
        try:
            all_lines.extend(fetch_m3u(src))
        except Exception as e:
            print(f"Warning: failed to fetch {src}: {e}")

    if not all_lines:
        raise RuntimeError("No M3U source lines fetched.")

    candidates = []
    seen_urls = set()
    for i in range(len(all_lines) - 1):
        if all_lines[i].startswith("#EXTINF") and not all_lines[i + 1].startswith("#"):
            ext = all_lines[i]
            url = all_lines[i + 1]
            if "//[" in url or url in seen_urls:
                continue
            seen_urls.add(url)
            m_g = re.search(r'group-title="([^"]+)"', ext)
            group = m_g.group(1) if m_g else "其他频道"
            name = ext.split(",")[-1].strip()
            if group in SKIP_GROUPS or any(k in name for k in SHOPPING_KW):
                continue
            candidates.append((i, group, name, ext, url))

    print(f"Testing {len(candidates)} IPv4 candidate streams...")
    ok_items = []
    with ThreadPoolExecutor(max_workers=40) as ex:
        futures = [ex.submit(check_stream, c) for c in candidates]
        for fut in as_completed(futures):
            res = fut.result()
            if res[6]:
                ok_items.append(res[:6])

    group_order = {g: i for i, g in enumerate(PRIORITY_GROUPS)}
    by_channel = {}
    first_idx = {}
    for idx, group, name, ext, url, dt in ok_items:
        key = (group, name)
        by_channel.setdefault(key, []).append((dt, ext, url))
        if key not in first_idx or idx < first_idx[key]:
            first_idx[key] = idx

    sorted_keys = sorted(
        by_channel.keys(),
        key=lambda k: (group_order.get(k[0], 99), k[0], first_idx[k]),
    )

    output_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
    group_counts = Counter()
    total_streams = 0
    for key in sorted_keys:
        group, _ = key
        group_counts[group] += 1
        for _, ext, url in sorted(by_channel[key], key=lambda x: x[0])[:3]:
            output_lines.append(ext)
            output_lines.append(url)
            total_streams += 1

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(output_lines) + "\n")

    print(f"Updated {OUTPUT_FILE}: {len(sorted_keys)} channels, {total_streams} IPv4 streams.")


if __name__ == "__main__":
    main()
