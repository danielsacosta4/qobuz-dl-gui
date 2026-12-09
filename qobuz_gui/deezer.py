"""Related artists from Deezer's public API (no account, no key). Used by Discover only; it never touches Qobuz.

Deezer allows 50 requests per 5 seconds, so requests are spaced, and answers are cached on disk
(an artist's Deezer id for 30 days, their related artists for 14).
"""

import threading
import time

import requests

from . import __version__, cache, matching

API = "https://api.deezer.com"
ID_TTL = 30 * cache.DAY
RELATED_TTL = 14 * cache.DAY
GAP = 0.15

_lock = threading.Lock()
_last = [0.0]
_session = requests.Session()
_session.headers.update({"User-Agent": f"qobuz-dl-gui/{__version__}", "Accept": "application/json"})


class DeezerError(Exception):
    pass


def _get(path, **params):
    for attempt in range(4):
        with _lock:
            wait = GAP - (time.time() - _last[0])
            if wait > 0:
                time.sleep(wait)
            _last[0] = time.time()
        r = _session.get(f"{API}/{path}", params=params, timeout=15)
        if r.status_code == 429:
            time.sleep(2 + attempt * 2)
            continue
        r.raise_for_status()
        body = r.json()
        err = body.get("error") if isinstance(body, dict) else None
        if err:
            if err.get("code") == 4:                       # too many requests: back off and try again
                time.sleep(2 + attempt * 2)
                continue
            if err.get("code") == 800:                     # nothing found
                return {}
            raise DeezerError(str(err.get("message") or err))
        return body if isinstance(body, dict) else {}
    raise DeezerError("Deezer is busy, try again in a minute")


def _artist(a):
    return {"id": f"dz{a.get('id')}", "name": str(a.get("name") or ""),
            "image": a.get("picture_medium") or a.get("picture") or "",
            "fans": int(a.get("nb_fan") or 0), "albums_count": int(a.get("nb_album") or 0)}


def pick(name, found):
    """The search hit that is this artist: the same name (ignoring case, accents and "The"), most fans first."""
    key = matching.norm_artist(name)
    same = [a for a in found if isinstance(a, dict) and matching.norm_artist(a.get("name")) == key]
    same.sort(key=lambda a: -(a.get("nb_fan") or 0))
    return same[0] if same else None


def find_artist(name):
    """{id, name, image, fans} for an artist name, or None when Deezer doesn't know them."""
    key = matching.norm_artist(name)
    if not key:
        return None
    hit = cache.get("deezer-artist", key, ID_TTL)
    if hit is not None:
        return hit or None
    found = (_get("search/artist", q=name, limit=10).get("data") or [])
    best = pick(name, found)
    out = dict(_artist(best), deezer_id=best.get("id")) if best else {}
    cache.put("deezer-artist", key, out)
    return out or None


def parse_related(body):
    out, seen = [], set()
    for a in (body or {}).get("data") or []:
        if not isinstance(a, dict):
            continue
        key = matching.norm_artist(a.get("name"))
        if key and key not in seen:
            seen.add(key)
            out.append(_artist(a))
    return out


def related(name, limit=25):
    """Artists Deezer relates to this one, closest first: [{id, name, image, fans, albums_count}]."""
    artist = find_artist(name)
    if not artist:
        return []
    dz = artist["deezer_id"]
    got = cache.get("deezer-related", dz, RELATED_TTL)
    if got is None:
        got = parse_related(_get(f"artist/{dz}/related", limit=limit))
        cache.put("deezer-related", dz, got)
    return got


def picture(url):
    """The bytes of an artist picture (cached for 30 days), or None."""
    if not url or not url.startswith("https://"):
        return None
    data = cache.read_file("deezer-pics", url, ID_TTL)
    if data is not None:
        return data
    try:
        r = _session.get(url, timeout=15)
        r.raise_for_status()
    except requests.RequestException:
        return None
    if not r.headers.get("Content-Type", "").startswith("image/"):
        return None
    cache.write_file("deezer-pics", url, r.content)
    return r.content
