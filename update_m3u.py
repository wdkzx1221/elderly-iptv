#!/usr/bin/env python3
"""Fetch, prioritize domestic China IPv4 CDNs, test real stream throughput, and curate ~200 elderly-friendly IPTV channels."""

import os
import re
import time
import urllib.parse
import urllib.request
from collections import Counter
from concurrent.futures import ThreadPoolExecutor, as_completed

SOURCE_URLS = [
    ("suxuang", "https://raw.githubusercontent.com/suxuang/myIPTV/refs/heads/main/ipv4.m3u"),
    ("vbskycn", "https://raw.githubusercontent.com/vbskycn/iptv/master/tv/iptv4.m3u"),
    ("yang", "https://raw.githubusercontent.com/YanG-1989/m3u/main/Gather.m3u"),
    ("guovin", "https://guovin.github.io/iptv-api/result.m3u"),
]
EPG_URL = "https://live.fanmingming.cn/e.xml"
OUTPUT_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "elderly_ipv4_200.m3u")

SHOPPING_KW = [
    "购物", "商城", "优选", "聚划算", "家有", "好享", "风尚",
    "快乐购", "优购物", "央广购物", "环球购物", "爱上购物", "时尚购物",
    "广播", "电台", "FM", "测试",
]
SKIP_GROUP_KW = ["更新时间", "游戏", "动画", "少儿", "广播", "电台", "购物"]

# Normalize group names so channels from different sources merge cleanly
def normalize_group(g: str, name: str) -> str:
    if "CCTV" in name.upper() or "CGTN" in name.upper() or "央视" in g:
        if "付费" in g or any(x in name for x in ["风云", "第一剧场", "怀旧", "世界地理", "兵器", "女性", "高尔夫", "台球", "文化精品"]):
            return "💰央视付费"
        return "📺央视频道"
    if "卫视" in name or "卫视" in g:
        return "📡卫视频道"
    if "剧场" in g or "剧场" in name or "影" in g or "电影" in name:
        return "🎬影视剧场"
    if "体育" in g or "体育" in name or "球" in name:
        return "🏀体育频道"
    if "港" in g or "澳" in g or "台" in g or "凤凰" in name or "TVB" in name.upper():
        return "🌊港·澳·台"
    if "安徽" in name or "安徽" in g:
        return "☘️安徽频道"
    if any(p in g for p in ["上海", "浙江", "江苏", "广东", "北京", "湖南", "湖北", "四川", "福建", "河北", "河南", "山东", "陕西", "广西", "黑龙江", "吉林", "辽宁", "云南", "贵州", "重庆", "海南", "甘肃"]):
        return "☘️地方频道"
    return "📺其他综合"


def normalize_name(name: str) -> str:
    n = name.strip()
    n = re.sub(r"\s*\[.*?\]", "", n)
    n = re.sub(r"(高清|HD|1080P|720P|超清)$", "", n, flags=re.IGNORECASE).strip()
    m = re.match(r"^CCTV-?(\d+)(\+?)$", n, flags=re.IGNORECASE)
    if m:
        return f"CCTV-{m.group(1)}{m.group(2)}"
    return n


def is_domestic_friendly(url: str, src_tag: str) -> int:
    """Return priority bonus: lower is better (0 = domestic China CDN, 1 = other)."""
    host = urllib.parse.urlparse(url).hostname or ""
    if host.endswith(".cn") or any(d in host for d in ["cztv.com", "cmvideo.cn", "bestv.cn", "cctv.com", "miguvideo.com"]):
        return 0
    if src_tag in ("suxuang", "yang", "vbskycn"):
        return 0
    return 1


def fetch_m3u(url: str) -> list[str]:
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=15) as resp:
        text = resp.read().decode("utf-8", errors="ignore")
    return [line.strip() for line in text.splitlines() if line.strip()]


def check_stream(item):
    idx, src_tag, group, name, ext, url = item
    t0 = time.monotonic()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 10)"})
        with urllib.request.urlopen(req, timeout=3.5) as resp:
            if resp.status not in (200, 206, 301, 302):
                return None
            data = resp.read(32768)
            if not data:
                return None
            text = data.decode("utf-8", errors="ignore")
            # If it's an m3u8 playlist, try fetching the first media segment or sub-playlist to verify real stream speed
            if "#EXTM3U" in text:
                sub_urls = [l.strip() for l in text.splitlines() if l.strip() and not l.strip().startswith("#")]
                if not sub_urls:
                    return None
                seg_url = urllib.parse.urljoin(resp.geturl(), sub_urls[0])
                req2 = urllib.request.Request(seg_url, headers={"User-Agent": "Mozilla/5.0 (Linux; Android 10)"})
                with urllib.request.urlopen(req2, timeout=3.5) as resp2:
                    if resp2.status not in (200, 206):
                        return None
                    chunk = resp2.read(16384)
                    if len(chunk) < 256:
                        return None
            dt = time.monotonic() - t0
            tier = is_domestic_friendly(url, src_tag)
            return (idx, tier, dt, group, name, ext, url)
    except Exception:
        return None


def main():
    candidates = []
    seen_urls = set()
    idx_counter = 0

    for src_tag, src_url in SOURCE_URLS:
        try:
            lines = fetch_m3u(src_url)
        except Exception as e:
            print(f"Warning: failed to fetch {src_tag} ({src_url}): {e}")
            continue

        for i in range(len(lines) - 1):
            if lines[i].startswith("#EXTINF") and not lines[i + 1].startswith("#"):
                ext = lines[i]
                url = lines[i + 1]
                if "//[" in url or not url.startswith("http") or url in seen_urls:
                    continue
                seen_urls.add(url)
                m_g = re.search(r'group-title="([^"]+)"', ext)
                raw_group = m_g.group(1) if m_g else ""
                raw_name = ext.split(",")[-1].strip()
                if any(k in raw_group for k in SKIP_GROUP_KW) or any(k in raw_name for k in SHOPPING_KW):
                    continue
                # Skip 4K streams if elderly TV box may stutter on HEVC/4K decoding
                if "4K" in raw_name.upper():
                    continue
                group = normalize_group(raw_group, raw_name)
                name = normalize_name(raw_name)
                # Rewrite group-title cleanly
                if m_g:
                    clean_ext = re.sub(r'group-title="[^"]+"', f'group-title="{group}"', ext)
                else:
                    clean_ext = ext.replace("#EXTINF:-1", f'#EXTINF:-1 group-title="{group}"', 1)
                clean_ext = re.sub(r",[^,]+$", f",{name}", clean_ext)
                candidates.append((idx_counter, src_tag, group, name, clean_ext, url))
                idx_counter += 1

    print(f"Testing {len(candidates)} IPv4 candidate streams across {len(SOURCE_URLS)} sources...")
    ok_items = []
    with ThreadPoolExecutor(max_workers=48) as ex:
        futures = [ex.submit(check_stream, c) for c in candidates]
        for fut in as_completed(futures):
            res = fut.result()
            if res is not None:
                ok_items.append(res)

    priority_groups = [
        "📺央视频道", "☘️安徽频道", "📡卫视频道", "🎬影视剧场",
        "💰央视付费", "🏀体育频道", "🌊港·澳·台", "☘️地方频道", "📺其他综合"
    ]
    group_order = {g: i for i, g in enumerate(priority_groups)}

    by_channel = {}
    for idx, tier, dt, group, name, ext, url in ok_items:
        key = (group, name)
        by_channel.setdefault(key, []).append((tier, dt, ext, url))

    # Sort channels: priority groups first, and within CCTV sort numerically
    def channel_sort_key(k):
        g, name = k
        m = re.match(r"^CCTV-(\d+)", name)
        num = int(m.group(1)) if m else 999
        return (group_order.get(g, 99), num, name)

    sorted_keys = sorted(by_channel.keys(), key=channel_sort_key)

    # Cap around 210 channels if more, prioritizing non-其他综合 groups
    if len(sorted_keys) > 215:
        sorted_keys = sorted_keys[:215]

    output_lines = [f'#EXTM3U x-tvg-url="{EPG_URL}"']
    group_counts = Counter()
    total_streams = 0
    for key in sorted_keys:
        group, _ = key
        group_counts[group] += 1
        # Domestic tier=0 first, then fastest dt, keep up to 3 lines per channel
        for _, _, ext, url in sorted(by_channel[key], key=lambda x: (x[0], x[1]))[:3]:
            output_lines.append(ext)
            output_lines.append(url)
            total_streams += 1

    with open(OUTPUT_FILE, "w", encoding="utf-8") as f:
        f.write("\n".join(output_lines) + "\n")

    print(f"Updated {OUTPUT_FILE}: {len(sorted_keys)} channels, {total_streams} streams.")
    for g in priority_groups:
        if group_counts[g]:
            print(f"  {g}: {group_counts[g]}")


if __name__ == "__main__":
    main()
