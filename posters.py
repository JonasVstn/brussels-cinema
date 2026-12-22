"""Look up each film on TMDB and write site/posters.js, so visitors need no key.

The key comes from the TMDB_KEY environment variable (a GitHub secret) and is never written to a file.
fixes.json corrects a wrong match: {"<Cinebel film number>": <TMDB film number>}, or 0 to use the title poster.
"""
import json
import os
import re
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")
API = os.environ.get("TMDB_API", "https://api.themoviedb.org/3")    # only the test changes this
KEY = os.environ.get("TMDB_KEY", "").strip()
DAY = 86400


class BadKey(Exception):
    pass


def call(path, **params):
    params = {k: v for k, v in params.items() if v}
    headers = {"Accept": "application/json", "User-Agent": "brussels-cinema-personal/1.0"}
    if KEY.startswith("eyJ"):
        headers["Authorization"] = "Bearer " + KEY
    else:
        params["api_key"] = KEY
    req = urllib.request.Request(f"{API}{path}?{urllib.parse.urlencode(params)}", headers=headers)
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401:
                raise BadKey from None
            if e.code == 404:
                return None
            if attempt == 3:
                raise RuntimeError(f"TMDB answered {e.code}") from None
            time.sleep(float(e.headers.get("Retry-After") or 2 * (attempt + 1)))
        except OSError:
            if attempt == 3:
                raise RuntimeError("TMDB could not be reached") from None
            time.sleep(2 * (attempt + 1))


def norm(s):
    s = "".join(c for c in unicodedata.normalize("NFD", s or "") if not unicodedata.combining(c)).lower()
    return re.sub(r"[\W_]+", " ", s.replace("&", " and ")).strip()


def lev(a, b):
    p = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        c = [i]
        for j, y in enumerate(b, 1):
            c.append(min(p[j] + 1, c[j - 1] + 1, p[j - 1] + (x != y)))
        p = c
    return p[-1]


def near(a, b):
    n = min(len(a), len(b))
    return a == b or (n >= 5 and lev(a, b) <= (2 if n >= 7 else 1))      # Zviagintsev / Zvyagintsev


def same_person(a, b):
    x, y = norm(a).split(), norm(b).split()
    return bool(x and y) and (any(near(t, x[-1]) for t in y) or any(near(t, y[-1]) for t in x))


def titles(f):
    return [t for t in [f["film"], *(f["also_known_as"] or "").split(" / ")] if t and t != "Short film compilation"]


def details(i):
    return call(f"/movie/{i}", language="en-US", append_to_response="credits,videos")


def pack(d):
    vids = (d.get("videos") or {}).get("results") or []
    cast = (d.get("credits") or {}).get("cast") or []
    return dict(id=d["id"], p=d.get("poster_path") or "", b=d.get("backdrop_path") or "", o=d.get("overview") or "", r=d.get("vote_average") or 0,
                n=d.get("vote_count") or 0, m=d.get("runtime") or 0,
                t=next((v["key"] for v in vids if v.get("site") == "YouTube" and v.get("type") == "Trailer"), ""),
                c=[x["name"] for x in cast[:4]], at=int(time.time()))


def look_up(f):
    """Search by every title Cinebel gives, then let the director decide. No agreement = no poster, rather than a wrong one."""
    if not f["director"]:
        return None
    want, seen, tried = [norm(t) for t in titles(f)], {}, set()

    def score(m):
        t = [norm(m.get("title")), norm(m.get("original_title"))]
        y = (m.get("release_date") or "")[:4]
        gap = abs(int(y) - f["year"]) if y and f["year"] else 1
        name = 3 if any(x in want for x in t) else 1 if any(x and (x in w or w in x) for x in t for w in want) else 0
        return name + (2 if gap == 0 else 1 if gap == 1 else -2 if gap > 2 else 0)

    mine = re.sub(r" and others$", "", f["director"])
    for year in (f["year"], None):
        for q in titles(f):
            for m in (call("/search/movie", query=q, year=year, include_adult="false", language="en-US") or {}).get("results") or []:
                seen[m["id"]] = m
        for m in sorted((x for x in seen.values() if x["id"] not in tried), key=score, reverse=True)[:3]:
            if score(m) < 1:
                break
            tried.add(m["id"])
            d = details(m["id"])
            if not d:
                continue
            who = [x["name"] for x in (d.get("credits") or {}).get("crew") or [] if x.get("job") == "Director"]
            if any(same_person(w, mine) for w in who) or (not who and score(m) == 5):
                return pack(d)
    return None


def read(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            text = f.read()
        return json.loads(text if path.endswith(".json") else re.search(r"=\s*(\{.*\})\s*;?\s*$", text, re.S)[1])
    except (OSError, TypeError, ValueError):
        return default


def main():
    films = read(os.path.join(SITE, "listings.js"), {}).get("films") or []
    old, fixes, out = read(os.path.join(SITE, "posters.js"), {}), read(os.path.join(HERE, "fixes.json"), {}), {}
    if not films:
        print("No listings found, so nothing to look up.")
        return 1
    if not KEY:
        print("TMDB_KEY is not set. Posters that were found before stay; new films get a title poster.")
    asked, problem = 0, None
    for f in films:
        fid, have = f["film_id"], old.get(f["film_id"])
        fix = fixes.get(fid)
        age = time.time() - have["at"] if have else None
        fresh = have and (have.get("id") == fix if fix else age < (30 if have.get("id") else 3) * DAY)
        if fix == 0:
            out[fid] = dict(at=int(time.time()))
        elif fresh or not KEY or problem:
            if have:
                out[fid] = have
        else:
            asked += 1
            try:
                d = details(fix) if fix else None
                out[fid] = pack(d) if d else look_up(f) or dict(at=int(time.time()))
            except BadKey:
                problem = "TMDB did not accept the key. Check the TMDB_KEY secret."
            except RuntimeError as e:
                print(f"  {f['film']}: {e}")
            if fid not in out and have:
                out[fid] = have
            time.sleep(0.05)
    path = os.path.join(SITE, "posters.js")
    with open(path + ".tmp", "w", encoding="utf-8") as f:
        f.write("window.POSTERS = " + json.dumps(out, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";\n")
    os.replace(path + ".tmp", path)
    none = [f["film"] for f in films if not (out.get(f["film_id"]) or {}).get("p")]
    print(f"{asked} films looked up. {len(films) - len(none)} of {len(films)} have a poster.")
    if none:
        print("Title poster for: " + "; ".join(none))
    if problem:
        print(problem)
        return 1
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
