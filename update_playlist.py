import re
import urllib.request

telugu_url = "https://iptv-org.github.io/iptv/languages/tel.m3u"
english_url = "https://iptv-org.github.io/iptv/languages/eng.m3u"

allowed_groups = {"movies", "documentary", "science", "education"}
allowed_keywords = (
    "nat geo", "national geographic", "discovery", "wild", "inwonder",
    "love nature", "bbc earth", "history", "smithsonian", "curiosity",
    "animal planet", "movie", "cinema", "film", "hollywood", "amc", "mgm", "tcm"
)
blocked_keywords = ("shop", "religious", "church", "news", "weather", "sport", "kids")

def parse_m3u(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        lines = resp.read().decode("utf-8", errors="ignore").splitlines()

    entries = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#EXTINF"):
            block = [line]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("#"):
                block.append(lines[i].strip())
                i += 1
            if i < len(lines) and lines[i].strip().startswith("http"):
                entries.append((line, block, lines[i].strip()))
        i += 1
    return entries

output = ['#EXTM3U url-tvg="https://iptv-org.github.io/epg/guides/en.xml"']
seen_urls = set()

# 1. Keep all Telugu channels
for meta, block, url in parse_m3u(telugu_url):
    if url not in seen_urls:
        output.extend(block + [url])
        seen_urls.add(url)

# 2. Add filtered English Movies & Nat Geo / Infotainment channels
for meta, block, url in parse_m3u(english_url):
    if url in seen_urls:
        continue

    meta_lower = meta.lower()
    channel_name = meta.split(",")[-1].strip().lower()

    group_match = re.search(r'group-title="([^"]*)"', meta_lower)
    groups = set(group_match.group(1).split(";")) if group_match else set()

    if any(b in channel_name for b in blocked_keywords):
        continue

    if (groups & allowed_groups) or any(k in channel_name for k in allowed_keywords):
        output.extend(block + [url])
        seen_urls.add(url)

with open("playlist.m3u", "w", encoding="utf-8") as f:
    f.write("\n".join(output) + "\n")

print(f"Saved {len(seen_urls)} channels to playlist.m3u")
