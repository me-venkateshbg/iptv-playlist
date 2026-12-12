from concurrent.futures import ThreadPoolExecutor
import re
import urllib.request

telugu_url = "https://iptv-org.github.io/iptv/languages/tel.m3u"
master_url = "https://iptv-org.github.io/iptv/index.m3u"

infotainment_keywords = (
    "nat geo", "national geographic", "natgeo", "nat geo wild", "natgeo wild",
    "discovery", "discovery science", "inwild", "real wild", "wild tv",
    "wildearth", "inwonder", "love nature", "bbc earth", "animal planet",
    "naturetime", "history tv18"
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

# Exclude non-English regional feeds and non-nature "wild" shows (keeps [Geo-blocked])
blocked_meta_keywords = (
    ".se@", ".dk@", ".no@", ".ru@", ".tr@", ".ar@", ".es@", ".fr@", ".de@",
    ".it@", ".pt@", ".br@", ".pl@", ".ro@", ".hu@", ".bg@", ".cz@", ".mx@", ".sa@",
    "latin america", "espanol", "czech", "brazil", "chile", "colombia", "france",
    "naturetime br", "naturetime es", "naturetime latam", "discovery kids",
    "wild 'n out", "wild at heart", "wildfire", "samsung wildlife"
)

# Indian CDNs and raw Indian IP relays that reject US GitHub runner probes but play in India
india_hosted_markers = (
    ".in/", "samsung-in", "samsungin", "samsungindia", "xiaomi-in", "xiaomiin",
    "jio", "tatasky", "airt", "yupp", "smartplaytv", "ottlive", "tangotv",
    "27.124.71.27", "103.175.73.12", "103.148.210.190"
)

def parse_m3u(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urllib.request.urlopen(req, timeout=45) as resp:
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
    name = re.sub(r"(\s*[\(\[][^)\]]*[\)\]])+\s*$", "", name).strip()
    return name

def set_group_title(meta_line, new_group):
    if 'group-title="' in meta_line:
        return re.sub(r'group-title="[^"]*"', f'group-title="{new_group}"', meta_line, count=1)
    return meta_line.replace("#EXTINF:-1", f'#EXTINF:-1 group-title="{new_group}"', 1)

def is_stream_alive(entry):
    meta, block, url = entry
    url_lower = url.lower()

    if any(marker in url_lower for marker in india_hosted_markers):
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
        with urllib.request.urlopen(req, timeout=6) as resp:
            if resp.status != 200:
                return False
            raw_bytes = resp.read(1024)
            if not raw_bytes:
                return False
            chunk = raw_bytes.decode("utf-8", errors="ignore").lower()
            if "<html" in chunk or "<!doctype" in chunk:
                return False
            if ".m3u8" in url_lower and "#extm3u" not in chunk:
                return False
            return True
    except Exception:
        return False

seen_urls = set()
live_telugu = []
live_infotainment_from_tel = []
infotainment_candidates = []
movie_candidates = []
sports_candidates = []

# 1. Keep 100% of tel.m3u intact without US probe filtering (History TV18 goes to 2. Infotainment)
for meta, block, url in parse_m3u(telugu_url):
    if url in seen_urls:
        continue
    if "history tv18" in meta.lower():
        block[0] = set_group_title(block[0], "2. Infotainment")
        live_infotainment_from_tel.append((meta, block, url))
    else:
        block[0] = set_group_title(block[0], "1. Telugu")
        live_telugu.append((meta, block, url))
    seen_urls.add(url)

# 2. Scan the entire iptv-org master playlist for additional Infotainment, Movies, and Sports
for meta, block, url in parse_m3u(master_url):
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

# 3. Verify live stream availability for non-tel.m3u streams in parallel
with ThreadPoolExecutor(max_workers=16) as pool:
    live_infotainment = live_infotainment_from_tel + [
        e for e, alive in zip(infotainment_candidates, pool.map(is_stream_alive, infotainment_candidates)) if alive
    ]
    live_movies = [e for e, alive in zip(movie_candidates, pool.map(is_stream_alive, movie_candidates)) if alive]
    live_sports = [e for e, alive in zip(sports_candidates, pool.map(is_stream_alive, sports_candidates)) if alive]

# 4. Guard against writing an empty playlist if upstream fails
if not live_telugu:
    raise RuntimeError("Upstream Telugu playlist returned 0 channels; aborting overwrite.")

# 5. Write playlist in exact group order
output = ['#EXTM3U url-tvg="https://iptv-org.github.io/epg/guides/en.xml"']
for _, block, url in live_telugu + live_infotainment + live_movies + live_sports:
    output.extend(block + [url])

with open("playlist.m3u", "w", encoding="utf-8") as f:
    f.write("\n".join(output) + "\n")

print(
    f"Saved {len(live_telugu)} Telugu, "
    f"{len(live_infotainment)}/{len(live_infotainment_from_tel) + len(infotainment_candidates)} live Infotainment, "
    f"{len(live_movies)}/{len(movie_candidates)} live Movie, and "
    f"{len(live_sports)}/{len(sports_candidates)} live Sports channels."
)
