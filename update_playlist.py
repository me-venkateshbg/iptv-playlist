from concurrent.futures import ThreadPoolExecutor
import re
import urllib.request

telugu_url = "https://iptv-org.github.io/iptv/languages/tel.m3u"
english_url = "https://iptv-org.github.io/iptv/languages/eng.m3u"
sports_url = "https://iptv-org.github.io/iptv/categories/sports.m3u"

infotainment_keywords = (
    "nat geo", "national geographic", "discovery", "inwild", "real wild",
    "wild tv", "wildearth", "inwonder", "love nature", "bbc earth",
    "animal planet", "naturetime"
)

allowed_movie_bases = {
    "movies now hd",
    "movies now",
    "hbo (united states)",
    "hbo",
    "hbo asia",
    "sony movies (united states)",
    "sony movies",
    "paramount movie channel",
    "paramount network (united states)",
    "paramount network",
}

movie_keywords = ("star movies",)
sports_keywords = ("star sports",)

blocked_meta_keywords = (
    "[geo-blocked]", ".se@", ".dk@", ".no@",
    "wild 'n out", "wild at heart", "wildfire", "samsung wildlife"
)

def parse_m3u(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        lines = resp.read().decode("utf-8", errors="ignore").splitlines()

    entries = []
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        if line.startswith("#EXTINF"):
            line = line.replace('http-user-agent="#EXTVLCOPT:http-user-agent=', 'http-user-agent="')
            block = [line]
            i += 1
            while i < len(lines) and lines[i].strip().startswith("#"):
                opt = lines[i].strip()
                if opt.startswith("#EXTVLCOPT:http-user-agent=#EXTVLCOPT:"):
                    opt = opt.replace("#EXTVLCOPT:http-user-agent=#EXTVLCOPT:", "#EXTVLCOPT:", 1)
                block.append(opt)
                i += 1
            if i < len(lines) and lines[i].strip().startswith("http"):
                entries.append((line, block, lines[i].strip()))
        i += 1
    return entries

def normalize_name(meta_line):
    name = meta_line.split(",")[-1].strip().lower()
    # Strip one or more trailing quality/status tags like (720p) [Not 24/7]
    name = re.sub(r"(\s*[\(\[][^)\]]*[\)\]])+\s*$", "", name).strip()
    return name

def set_group_title(meta_line, new_group):
    if 'group-title="' in meta_line:
        return re.sub(r'group-title="[^"]*"', f'group-title="{new_group}"', meta_line, count=1)
    return meta_line.replace("#EXTINF:-1", f'#EXTINF:-1 group-title="{new_group}"', 1)

def is_stream_alive(entry):
    meta, block, url = entry
    if ".in/" in url.lower() or "tatasky" in url.lower() or "jio" in url.lower():
        return True

    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)",
        "Accept": "*/*",
    }
    for b in block:
        if b.startswith("#EXTVLCOPT:http-user-agent="):
            headers["User-Agent"] = b.split("=", 1)[1]
        elif b.startswith("#EXTVLCOPT:http-referrer="):
            headers["Referer"] = b.split("=", 1)[1]

    try:
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=8) as resp:
            if resp.status != 200:
                return False
            chunk = resp.read(1024).decode("utf-8", errors="ignore")
            if ".m3u8" in url.lower() and "#EXTM3U" not in chunk:
                return False
            return True
    except Exception:
        return False

seen_urls = set()
telugu_entries = []
infotainment_candidates = []
movie_candidates = []
sports_candidates = []

# 1. Telugu channels
for meta, block, url in parse_m3u(telugu_url):
    if "[geo-blocked]" in meta.lower() or url in seen_urls:
        continue
    block[0] = set_group_title(block[0], "1. Telugu")
    telugu_entries.append((meta, block, url))
    seen_urls.add(url)

# 2. English playlist -> Infotainment, Movies, Star Sports
for meta, block, url in parse_m3u(english_url):
    if url in seen_urls:
        continue

    meta_lower = meta.lower()
    raw_name = meta.split(",")[-1].strip().lower()
    base_name = normalize_name(meta)

    if any(b in meta_lower for b in blocked_meta_keywords):
        continue

    if base_name in allowed_movie_bases or any(k in raw_name for k in movie_keywords):
        block[0] = set_group_title(block[0], "3. English Movies")
        movie_candidates.append((meta, block, url))
        seen_urls.add(url)
    elif any(k in raw_name for k in infotainment_keywords):
        block[0] = set_group_title(block[0], "2. Infotainment")
        infotainment_candidates.append((meta, block, url))
        seen_urls.add(url)
    elif any(k in raw_name for k in sports_keywords):
        block[0] = set_group_title(block[0], "4. Sports")
        sports_candidates.append((meta, block, url))
        seen_urls.add(url)

# 3. Sports category playlist -> catch remaining Star Sports streams
for meta, block, url in parse_m3u(sports_url):
    if url in seen_urls:
        continue

    meta_lower = meta.lower()
    raw_name = meta.split(",")[-1].strip().lower()

    if any(b in meta_lower for b in blocked_meta_keywords):
        continue

    if any(k in raw_name for k in sports_keywords):
        block[0] = set_group_title(block[0], "4. Sports")
        sports_candidates.append((meta, block, url))
        seen_urls.add(url)

# 4. Live stream check in parallel
with ThreadPoolExecutor(max_workers=12) as pool:
    live_infotainment = [e for e, alive in zip(infotainment_candidates, pool.map(is_stream_alive, infotainment_candidates)) if alive]
    live_movies = [e for e, alive in zip(movie_candidates, pool.map(is_stream_alive, movie_candidates)) if alive]
    live_sports = [e for e, alive in zip(sports_candidates, pool.map(is_stream_alive, sports_candidates)) if alive]

# 5. Guard against writing an empty playlist if upstream fails
if not telugu_entries:
    raise RuntimeError("Upstream Telugu playlist returned 0 channels; aborting overwrite.")

# 6. Write playlist in exact group order
output = ['#EXTM3U url-tvg="https://iptv-org.github.io/epg/guides/en.xml"']
for _, block, url in telugu_entries + live_infotainment + live_movies + live_sports:
    output.extend(block + [url])

with open("playlist.m3u", "w", encoding="utf-8") as f:
    f.write("\n".join(output) + "\n")

print(
    f"Saved {len(telugu_entries)} Telugu, "
    f"{len(live_infotainment)}/{len(infotainment_candidates)} live Infotainment, "
    f"{len(live_movies)}/{len(movie_candidates)} live Movie, and "
    f"{len(live_sports)}/{len(sports_candidates)} live Sports channels."
)
