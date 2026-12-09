"""Discover: artists you don't have yet that are related to the ones you do, optionally weighted by what you play.
Free of Qt, and it never contacts Qobuz. Related artists come from your Navidrome server (getArtistInfo2, which
needs Last.fm set up on the server) and from Deezer's public API (no key). Qobuz is only asked later, when you
press a button.
"""

import math
import os
import time
from collections import Counter

from . import classify, matching

NAVIDROME, DEEZER, BOTH = "navidrome", "deezer", "both"
SOURCE_LABELS = {BOTH: "Navidrome and Deezer", NAVIDROME: "Navidrome (Last.fm)", DEEZER: "Deezer"}

SKIP_ARTISTS = {"various artists", "various", "va", "unknown artist"}
NO_DATA = ("Navidrome returned no similar artists. It gets them from Last.fm, so the server needs a Last.fm API "
           "key (Navidrome setting LastFM.ApiKey) and your artists need to be known there.")


class DiscoverError(Exception):
    pass


# ---- your library -----------------------------------------------------------------------
def library_artists(albums):
    """(norm name -> display name, norm name -> number of albums) for Navidrome's album list.
    Joined names ("A • B") count for each artist, never as one."""
    names, counts = {}, Counter()
    for al in albums:
        for n in matching.artist_names(al.get("artist", ""), al):
            if matching.ARTIST_SEPARATORS.search(n):
                continue
            key = matching.norm_artist(n)
            if key and key not in SKIP_ARTISTS:
                names.setdefault(key, n)
                counts[key] += 1
    return names, counts


def artist_ids(albums):
    """norm name -> Navidrome artist id, for albums by a single artist."""
    out = {}
    for al in albums:
        name, aid = al.get("artist", ""), al.get("artistId")
        if aid and not matching.ARTIST_SEPARATORS.search(name):
            out.setdefault(matching.norm_artist(name), aid)
    return out


def artist_weights(frequent, starred):
    """norm artist -> how much you listen to them, from the most-played and starred album lists.
    Play counts are used when the server sends them, otherwise the position in the list."""
    w = Counter()
    n = len(frequent)
    for i, al in enumerate(frequent):
        plays = al.get("playCount") or 0
        value = math.log1p(float(plays)) if plays else (n - i) / max(n, 1) * 2
        for name in matching.artist_names(al.get("artist", ""), al):
            if not matching.ARTIST_SEPARATORS.search(name):
                w[matching.norm_artist(name)] += value
    for al in starred:
        for name in matching.artist_names(al.get("artist", ""), al):
            if not matching.ARTIST_SEPARATORS.search(name):
                w[matching.norm_artist(name)] += 2.0
    w.pop("", None)
    return dict(w)


def pick_sources(names, counts, weights, limit):
    """The library artists to ask about, most-played first (then those with the most albums)."""
    order = sorted(names, key=lambda k: (-weights.get(k, 0.0), -counts[k], names[k].casefold()))
    return [names[k] for k in order[:limit]]


def parse_similar(info):
    """[{id, name}] from a Navidrome getArtistInfo2 answer. Artists the server doesn't have come without an id."""
    out, seen = [], set()
    for a in ((info or {}).get("artistInfo2") or {}).get("similarArtist") or []:
        name = a.get("name") if isinstance(a, dict) else None
        key = matching.norm_artist(name)
        if key and key not in seen:
            seen.add(key)
            out.append({"id": a.get("id") or name, "name": str(name), "albums_count": a.get("albumCount") or 0,
                        "image": ""})
    return out


def merge(similar_by_source, library_keys, dismissed=(), weights=None):
    """Suggestions from {library artist: [similar artists]}: artists you don't have or dismissed,
    scored by how many of your artists point to them (more when you play those artists a lot)."""
    weights = weights or {}
    top = max(weights.values()) if weights else 0
    dismissed = set(dismissed)
    found = {}
    for source, sims in similar_by_source.items():
        bonus = weights.get(matching.norm_artist(source), 0.0) / top if top else 0.0
        for a in sims:
            key = matching.norm_artist(a["name"])
            if not key or key in library_keys or key in SKIP_ARTISTS:
                continue
            s = found.setdefault(key, {"key": key, "id": a["id"], "name": a["name"],
                                       "image": a.get("image", ""), "albums_count": a.get("albums_count", 0),
                                       "fans": a.get("fans", 0), "because": [], "score": 0.0, "dismissed": key in dismissed})
            if source not in s["because"]:
                s["because"].append(source)
                s["score"] += 1 + bonus
    out = sorted(found.values(), key=lambda s: (-s["score"], -len(s["because"]), s["name"].casefold()))
    for s in out:
        s["score"] = round(s["score"], 2)
    return out


def latest_studio(items, wiki=None):
    """The newest studio album among an artist's releases (Qobuz album dicts). With a Wikipedia list
    ([{title, year}]), the Qobuz copy of its newest studio album that Qobuz has."""
    if wiki:
        from . import studio as studio_mod
        for w in sorted(wiki, key=lambda w: w.get("year") or 0, reverse=True):
            hits = studio_mod.find_qobuz(w["title"], items)
            if hits:
                return hits[0]
    studio = [i for i in classify.prefer_explicit(classify.dedupe(items))
              if classify.release_kind(i) == "Studio album"]
    studio.sort(key=lambda i: str(i.get("release_date_original") or ""), reverse=True)
    return studio[0] if studio else None


def _subdirs(path):
    try:
        return sorted((e for e in os.scandir(path) if e.is_dir() and not e.name.startswith((".", "_"))),
                      key=lambda e: e.name.casefold())
    except OSError:
        return []


def folder_artists(root):
    """(norm name -> display name, norm name -> number of album folders) from the artist folders of a library
    folder, for when Navidrome isn't set up. Letter folders (A … Z, #) hold the artists; other folders at the top
    are artists themselves."""
    names, counts = {}, Counter()
    for top in _subdirs(root):
        letter_folder = len(top.name) == 1 and (top.name.isalpha() or top.name == "#")
        for e in (_subdirs(top.path) if letter_folder else [top]):
            key = matching.norm_artist(e.name)
            if not key or key in SKIP_ARTISTS:
                continue
            names.setdefault(key, e.name)
            counts[key] += len(_subdirs(e.path))
    return names, counts


def combine(*lists):
    """One list of related artists from several sources: each artist once, in the order first seen (the closest
    first), keeping a picture and a fan count when any source has one."""
    out, at = [], {}
    for found in lists:
        for a in found or []:
            key = matching.norm_artist(a.get("name"))
            if not key:
                continue
            if key in at:
                have = out[at[key]]
                for field in ("image", "fans"):
                    if not have.get(field) and a.get(field):
                        have[field] = a[field]
                continue
            at[key] = len(out)
            out.append(dict(a))
    return out


def _deezer_related():
    from . import deezer
    return deezer.related


def _ask(name, aid, nd, use_nd, use_dz, related, tally):
    """Related artists for one artist from the chosen sources. tally counts answers and failures."""
    from_nd, from_dz = [], []
    if use_nd and aid:
        tally["nd_asked"] += 1
        try:
            from_nd = parse_similar(nd.artist_info(aid))
        except Exception:
            from_nd = []
        tally["nd_found"] += bool(from_nd)
    if use_dz:
        tally["dz_asked"] += 1
        try:
            from_dz = related(name)
        except Exception as e:
            tally["dz_failed"] += 1
            tally["dz_error"] = str(e) or e.__class__.__name__
        tally["dz_found"] += bool(from_dz)
    return combine(from_nd, from_dz)


def _tally():
    return {"nd_asked": 0, "nd_found": 0, "dz_asked": 0, "dz_found": 0, "dz_failed": 0, "dz_error": ""}


def _no_answer(tally, use_nd, use_dz):
    """The reason nothing came back, or "" when something did."""
    if tally["nd_found"] or tally["dz_found"]:
        return ""
    if use_dz and tally["dz_asked"] and tally["dz_failed"] == tally["dz_asked"]:
        reason = f"Couldn't reach Deezer ({tally['dz_error'][:120]})."
        return reason + (" " + NO_DATA if use_nd and tally["nd_asked"] else "")
    if use_nd and tally["nd_asked"] and not use_dz:
        return NO_DATA
    return ""


def _source_note(tally, use_nd, use_dz):
    if use_nd and use_dz and tally["nd_asked"] and not tally["nd_found"] and tally["dz_found"]:
        return "Navidrome sent no similar artists (it needs a Last.fm key), so these all come from Deezer."
    if use_dz and tally["dz_failed"] and tally["dz_found"] + tally["nd_found"]:
        return f"Deezer didn't answer for {tally['dz_failed']} of your artists."
    return ""


def find_suggestions(nd, weigh=True, top_n=40, dismissed=(), progress=None, should_stop=None, gap=0.05,
                     source=NAVIDROME, folder="", related=None):
    """The whole search: your artists from Navidrome (nd, a navidrome.Navidrome) or, without it, from the artist
    folders of the library folder; their related artists from Navidrome and/or Deezer (source).
    Returns (suggestions, note)."""
    progress = progress or (lambda *_: None)
    should_stop = should_stop or (lambda: False)
    related = related or _deezer_related()
    weights, note = {}, ""
    if nd is not None:
        albums = nd.all_albums()
        names, counts = library_artists(albums)
        ids = artist_ids(albums)
    elif folder:
        names, counts = folder_artists(folder)
        ids, weigh = {}, False
        if not names:
            raise DiscoverError("No artist folders found in the library folder.")
    else:
        raise DiscoverError("Set up the Navidrome connection or the library folder in Settings first: Discover "
                            "starts from the artists you already have.")
    use_nd = nd is not None and source in (BOTH, NAVIDROME)
    use_dz = source in (BOTH, DEEZER) or nd is None
    if weigh:
        try:
            weights = artist_weights(nd.album_list("frequent", 200), nd.album_list("starred", 200))
            if not weights:
                note = "Navidrome has no play counts or starred albums yet, so every artist counts the same."
        except Exception as e:
            note = f"Couldn't read your plays from Navidrome ({str(e)[:100]}); every artist counts the same."
    sources = pick_sources(names, counts, weights, top_n)
    similar, tally = {}, _tally()
    for n, name in enumerate(sources, 1):
        if should_stop():
            break
        progress(n, len(sources), name)
        aid = ids.get(matching.norm_artist(name))
        if not aid and not use_dz:
            continue
        found = _ask(name, aid, nd, use_nd, use_dz, related, tally)
        if found:
            similar[name] = found
        time.sleep(gap)
    problem = _no_answer(tally, use_nd, use_dz)
    if problem:
        raise DiscoverError(problem)
    extra = _source_note(tally, use_nd, use_dz)
    note = " ".join(x for x in (note, extra) if x)
    return merge(similar, set(names), dismissed, weights), note


def like(name, nd=None, source=BOTH, library=None, dismissed=(), related=None):
    """Artists related to one artist (in your library or not), closest first, without the ones you have.
    library: (norm names you have, {norm name: Navidrome artist id}). Returns (suggestions, note)."""
    related = related or _deezer_related()
    keys, ids = library or (set(), {})
    use_nd = nd is not None and source in (BOTH, NAVIDROME)
    use_dz = source in (BOTH, DEEZER) or not use_nd
    me = matching.norm_artist(name)
    aid = ids.get(me)
    tally = _tally()
    found = _ask(name, aid, nd, use_nd, use_dz, related, tally)
    problem = _no_answer(tally, use_nd, use_dz)
    if problem:
        raise DiscoverError(problem)
    dismissed = set(dismissed)
    rows, owned = [], 0
    for a in found:
        key = matching.norm_artist(a["name"])
        if key == me or key in SKIP_ARTISTS:
            continue
        if key in keys:
            owned += 1
            continue
        rows.append({"key": key, "id": a["id"], "name": a["name"], "image": a.get("image", ""),
                     "albums_count": a.get("albums_count", 0), "fans": a.get("fans", 0), "because": [name], "score": 0.0,
                     "dismissed": key in dismissed})
    for i, r in enumerate(rows):
        r["score"] = round(1 - i / max(len(rows), 1), 2)
    note = ""
    if use_nd and not aid and not use_dz:
        note = f"{name} isn't in your Navidrome library, so Navidrome can't say who is like them."
    elif not found:
        note = f"Neither source knows artists like {name}." if use_nd and use_dz else f"No artists like {name} found."
    if owned:
        note = (note + " " if note else "") + f"{owned} you already have {'is' if owned == 1 else 'are'} left out."
    return rows, note
