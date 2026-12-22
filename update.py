"""Fetch this week's Brussels screenings from Cinebel and rewrite listings.js.

Run it with "Update listings.bat" or: python update.py
Needs Python 3.8+ and nothing else. Your TMDB key is not used or read here.
"""
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.request
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
SITE = os.path.join(HERE, "site")                             # there in the online version, not on the PC
HOSTED = os.path.isdir(SITE)
OUT = os.path.join(SITE if HOSTED else HERE, "listings.js")
BASE = os.environ.get("CINEBEL", "https://cinebel.dhnet.be")   # only the test changes this
PAUSE = float(os.environ.get("CINEBEL_PAUSE", "0.6"))           # seconds between pages, to go easy on the site

# Cinebel's number for each cinema (from its web address), the name to show, the address.
CINEMAS = {
    691: ("Galeries", "Galerie de la Reine 26, 1000 Brussels"),
    693: ("Aventure", "Galerie du Centre, Rue des Fripiers 15, 1000 Brussels"),
    706: ("Cinematek", "Rue Baron Horta 9, 1000 Brussels"),
    707: ("Nova", "Rue d'Arenberg 3, 1000 Brussels"),
    712: ("Bozar", "Rue Ravenstein 23, 1000 Brussels"),
    713: ("UGC De Brouckère", "Place de Brouckère 38, 1000 Brussels"),
    716: ("Kinepolis Brussels", "Boulevard du Centenaire 20, 1020 Brussels"),
    725: ("Flagey", "Place Sainte-Croix, 1050 Brussels"),
    730: ("UGC Toison d'Or", "Avenue de la Toison d'Or 8-17, 1050 Brussels"),
    731: ("Vendôme", "Chaussée de Wavre 18, 1050 Brussels"),
    739: ("Le Stockel", "Avenue de Hinnisdael 17, 1150 Brussels"),
    1115: ("Moviemills (Docks Bruxsel)", "Quai des Usines 163, 1030 Brussels"),
    1118: ("Palace", "Boulevard Anspach 85, 1000 Brussels"),
    1130: ("CinéBrel (Fondation Jacques Brel)", "Place de la Vieille Halle aux Blés, 1000 Brussels"),
}
COUNTRY = dict(US="USA", GB="UK", BE="Belgium", DE="Germany", IT="Italy", FR="France", AR="Argentina", JP="Japan", DK="Denmark",
               HK="Hong Kong", HU="Hungary", TW="Taiwan", RU="Russia", MX="Mexico", CH="Switzerland", IR="Iran", SU="Soviet Union",
               LV="Latvia", RO="Romania", ES="Spain", NO="Norway", IE="Ireland", PH="Philippines", NL="Netherlands", SE="Sweden",
               FI="Finland", PL="Poland", PT="Portugal", CZ="Czechia", AT="Austria", CA="Canada", AU="Australia", NZ="New Zealand",
               BR="Brazil", CL="Chile", CO="Colombia", CN="China", KR="South Korea", IN="India", TR="Turkey", GR="Greece", IL="Israel",
               LU="Luxembourg", IS="Iceland", UA="Ukraine", MA="Morocco", TN="Tunisia", DZ="Algeria", EG="Egypt", SN="Senegal", ZA="South Africa")
GENRE = {"Comédie dramatique": "Comedy-drama", "Comédie musicale": "Musical", "Film d'animation": "Animation", "Film familial": "Family",
         "Film noir": "Film noir", "Film musical": "Musical", "Dessin animé": "Animation", "Court métrage": "Short film", "Biopic": "Biopic",
         "Science-fiction": "Sci-fi", "Drame": "Drama", "Horreur": "Horror", "Documentaire": "Documentary", "Thriller": "Thriller",
         "Romance": "Romance", "Road-Movie": "Road movie", "Comédie": "Comedy", "Fantastique": "Fantasy", "Policier": "Crime",
         "Mystère": "Mystery", "Aventure": "Adventure", "Guerre": "War", "Musical": "Music", "Action": "Action",
         "Experimental": "Experimental", "Historique": "Historical", "Western": "Western"}
NOTE = {"+ courts métrages": "+ short films", "Avant-première en présence de l'équipe du film": "Preview with the film team",
        "Avant-première": "Preview", "En présence du réalisateur": "Director present", "En présence de la réalisatrice": "Director present",
        "+ Q&A avec la réalisatrice": "+ Q&A with the director", "+ Q&A avec le réalisateur": "+ Q&A with the director"}
FORMAT = {"Imax": "IMAX", "LaserUltra": "Laser Ultra"}


# ---------- a very small HTML tree, so there is nothing to install ----------
class Node:
    def __init__(self, tag, attrs=(), parent=None):
        self.tag, self.attrs, self.parent, self.kids = tag, dict(attrs), parent, []

    def all(self, tag=None, cls=None):
        for k in self.kids:
            if isinstance(k, Node):
                if (not tag or k.tag == tag) and (not cls or cls in (k.attrs.get("class") or "").split()):
                    yield k
                yield from k.all(tag, cls)

    def first(self, tag=None, cls=None):
        return next(self.all(tag, cls), None)

    def text(self, skip=None):
        out = []
        for k in self.kids:
            if isinstance(k, str):
                out.append(k)
            elif not (skip and skip in (k.attrs.get("class") or "").split()):
                out.append(" " + k.text(skip) + " " if k.tag in ("p", "div", "li", "td", "br", "dd", "dt") else k.text(skip))
        return "".join(out)


class Tree(HTMLParser):
    VOID = {"img", "br", "input", "link", "meta", "hr", "col", "area", "base", "wbr", "source", "param"}

    def __init__(self, html):
        super().__init__(convert_charrefs=True)
        self.root = self.at = Node("root")
        self.feed(html)
        self.close()

    def handle_starttag(self, tag, attrs):
        n = Node(tag, attrs, self.at)
        self.at.kids.append(n)
        if tag not in self.VOID:
            self.at = n

    def handle_startendtag(self, tag, attrs):
        self.at.kids.append(Node(tag, attrs, self.at))

    def handle_endtag(self, tag):
        n = self.at
        while n is not self.root and n.tag != tag:
            n = n.parent
        if n is not self.root:
            self.at = n.parent

    def handle_data(self, data):
        self.at.kids.append(data)


def clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def get(path):
    req = urllib.request.Request(BASE + path, headers={"User-Agent": "brussels-cinema-personal/1.0 (one person, weekly)"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=30) as r:
                return r.read().decode("utf-8", "replace")
        except Exception:
            if attempt == 2:
                raise
            time.sleep(3 * (attempt + 1))


# ---------- reading the pages ----------
def full_date(ddmm, today):
    d, m = map(int, ddmm.split("/"))
    day = dt.date(today.year, m, d)
    if (today - day).days > 60:          # listed in December for January
        day = dt.date(today.year + 1, m, d)
    elif (day - today).days > 300:       # listed in January, still showing a December date
        day = dt.date(today.year - 1, m, d)
    return day.isoformat()


def note_text(n):
    if not n:
        return None
    return NOTE.get(n) or re.sub(r'" de ', '" by ', n.replace(' et "', ' and "'))


def read_film(box, info):
    href = next(a.attrs["href"] for a in box.all("a") if "/film/" in (a.attrs.get("href") or ""))
    fid = re.search(r"/film/(\d+)", href)[1]
    heading = box.first("h4")
    head = clean(heading.text() if heading else "").replace(" L' ", " L'")
    title, also = head, None
    m = re.match(r"^(.*\S) \((.+)\)$", head)
    if m and "courts métrages" in m[2]:
        title, also = m[1], "Short film compilation"
    elif m:
        title, also = m[2], m[1]
    ul = info.first("ul")
    facts = [clean(li.text()) for li in ul.all("li")] if ul else []
    cy = next((re.match(r"^([A-Z]{2})?\s*-\s*(\d{4})?$", f) for f in facts if re.match(r"^([A-Z]{2})?\s*-\s*(\d{4})?$", f)), None)
    run = next((re.match(r"^(\d)h(\d\d)$", f) for f in facts if re.match(r"^\dh\d\d$", f)), None)
    aud = info.first("li", "movieAudience")
    img = aud.first("img") if aud else None
    age = (img.attrs.get("alt") or "") if img else ""
    num = re.search(r"\d+", age)
    people = box.first(cls="moviePersonList")
    para = people.first("p") if people else None
    by = re.sub(r" ,", ",", clean(para.text())) if para else ""
    who = re.match(r"^de (.*?)(?: avec |$)", by)
    director = re.sub(r"\s*…$", " and others", who[1]).strip() if who else ""
    minutes = int(run[1]) * 60 + int(run[2]) if run else 0
    return dict(film_id=fid, film=title, also_known_as=also, director=director or None,
                country=(COUNTRY.get(cy[1], cy[1]) if cy and cy[1] else None), year=int(cy[2]) if cy and cy[2] else None,
                minutes=minutes or None, age="All ages" if age == "Tout public" else num[0] + "+" if num else None,
                genres=None, link=f"https://cinebel.dhnet.be/film/{fid}/x")


def read_cinema(html, today):
    """Returns ({film_id: film}, [(film_id, date, time, version, subtitles, format, note)])."""
    root, films, rows = Tree(html).root, {}, []
    if "Cinebel" not in html or not root.first("select"):
        raise ValueError("this does not look like a Cinebel page")
    for box in root.all(cls="subSection"):
        info = box.first(cls="scheduleMovieInfos")
        if not info:
            continue
        film = read_film(box, info)
        found = False
        for tr in info.all("tr"):
            date, cells = tr.first("span", "date"), [k for k in tr.kids if isinstance(k, Node) and k.tag == "td"]
            if not date or len(cells) < 4:
                continue
            version, _, subs = clean(cells[0].text()).partition("S.t.")
            techno = cells[2].first("img")
            tech = techno.attrs.get("alt") if techno else ""
            fmt = " ".join(x for x in (FORMAT.get(tech, tech), "3D" if clean(cells[1].text()) == "3D" else "") if x)
            note = note_text(clean(cells[-1].text(skip="hours")))
            hours = cells[-1].first(cls="hours")
            for span in hours.all("span") if hours else ():
                t = clean(span.text())
                if re.match(r"^\d\d:\d\d$", t):
                    found = True
                    rows.append((film["film_id"], full_date(clean(date.text()), today), t, clean(version),
                                 clean(subs).replace("ang", "en").upper() or None, fmt or None, note))
        if found:
            films[film["film_id"]] = film
    return films, rows


def read_genres(html):
    m = re.search(r"Genres?\s*:\s*(.*?)\s*(?:Année de production|Date de sortie|Durée|Synopsis)", clean(Tree(html).root.text()))
    out, rest = [], m[1] if m else ""
    for fr in sorted(GENRE, key=len, reverse=True):      # longest first: "Comédie dramatique" before "Comédie"
        for hit in list(re.finditer(r"(?<!\S)" + re.escape(fr) + r"(?!\S)", rest)):
            out.append((hit.start(), GENRE[fr]))
            rest = rest[:hit.start()] + "\0" * len(fr) + rest[hit.end():]
    return ", ".join(dict.fromkeys(g for _, g in sorted(out))) or None


# ---------- the update ----------
def load_old():
    try:
        with open(OUT, encoding="utf-8") as f:
            return json.loads(re.search(r"=\s*(\{.*\})\s*;?\s*$", f.read(), re.S)[1])
    except (OSError, TypeError, ValueError):
        return dict(films=[], cinemas=[], rows=[])


def main():
    today, old = dt.date.today(), load_old()
    known = {f["film_id"]: f for f in old["films"]}
    films, rows, empty, failed = {}, [], [], []
    print("Getting the screenings from Cinebel...\n")
    for cid, (name, _) in CINEMAS.items():
        try:
            got, found = read_cinema(get(f"/cinema/{cid}/x"), today)
            for fid, f in got.items():
                films.setdefault(fid, f)
            rows += [(r[0], name) + r[1:] for r in found]
            if not found:
                empty.append(name)
            print(f"  {name:36}{len(found):5} screenings")
        except Exception as e:
            failed.append(name)
            kept = [r for r in old["rows"] if old["cinemas"][r[1]]["cinema"] == name and r[2] >= today.isoformat()]
            for r in kept:
                f = old["films"][r[0]]
                films.setdefault(f["film_id"], f)
                rows.append((f["film_id"], name) + tuple(r[2:]))
            print(f"  {name:36}  could not be read ({e}). Kept {len(kept)} earlier listings.")
        time.sleep(PAUSE)

    # Never replace good listings with a broken read.
    if len(failed) > len(CINEMAS) / 2 or len(rows) < 100:
        print(f"\nStopped: only {len(rows)} screenings, {len(failed)} cinemas failed. Your listings were not changed.")
        print("Check your connection. If it keeps happening, Cinebel has probably changed its pages.")
        return 1

    new = [f for i, f in films.items() if i not in known]
    print(f"\nLooking up the genres of {len(new)} new films..." if new else "\nNo new films.")
    for f in films.values():
        if f["film_id"] in known:
            f["genres"] = known[f["film_id"]].get("genres")
    for f in new:
        try:
            f["genres"] = read_genres(get(f"/film/{f['film_id']}/x"))
        except Exception as e:
            print(f"  {f['film']}: no genre ({e})")
        time.sleep(PAUSE / 2)

    rows = sorted(set(rows), key=lambda r: (r[2], r[3], films[r[0]]["film"], r[1], r[4], r[5] or "", r[6] or ""))
    flist = sorted(films.values(), key=lambda f: int(f["film_id"]))
    used = {r[1] for r in rows}
    clist = [dict(cinema=n, address=a, link=f"https://cinebel.dhnet.be/cinema/{c}/x") for c, (n, a) in CINEMAS.items() if n in used]
    fi, ci = {f["film_id"]: i for i, f in enumerate(flist)}, {c["cinema"]: i for i, c in enumerate(clist)}
    data = dict(collected=today.isoformat(), empty=empty, films=flist, cinemas=clist, rows=[[fi[r[0]], ci[r[1]], *r[2:]] for r in rows])
    if os.path.exists(OUT) and not HOSTED:                       # online, git keeps the old versions
        os.replace(OUT, os.path.join(HERE, "listings.backup.js"))
    with open(OUT + ".tmp", "w", encoding="utf-8") as f:
        f.write("window.LISTINGS = " + json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/") + ";\n")
    os.replace(OUT + ".tmp", OUT)
    print(f"\nDone: {len(rows)} screenings of {len(flist)} films at {len(clist)} cinemas, up to {rows[-1][2]}.")
    if failed:
        print("Still on earlier listings: " + ", ".join(failed) + ". Run this again later.")
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    sys.exit(main())
