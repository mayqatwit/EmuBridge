

"""Game recommendations for EmuBridge.

How it works
------------
1. Your play history (.emulator_bridge.json) is turned into a "taste profile":
   the more you played a game, the more its genres/tags count.
2. Each played game is looked up in two places:
     * the built-in CATALOG below (rich tags, ratings), and
     * VGCollect (live, cached): genre, item page and box art.
3. Every catalog game you don't own is scored by how well its tags/genres
   match your profile, plus a small bonus for its rating.
4. No history, or nothing could be matched?  You get the top-rated games
   on the consoles your config supports.

VGCollect has no public API, so it is read the same way a browser reads it
(search page + item page). Everything fetched is cached in
~/.emubridge_cache/ so the app works offline after the first run, and if the
site can't be reached the recommender still works from the catalog.
Only the Python standard library is used - no new requirements.
"""
from __future__ import annotations

import difflib
import hashlib
import html
import json
import os
import re
import threading
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import config

# ---- consoles -----------------------------------------------------------------
# platform code -> (display name, emulator key in config.EMULATORS, VGCollect labels)
PLATFORMS: Dict[str, Tuple[str, str, Tuple[str, ...]]] = {
    "ps1": ("PlayStation", "duckstation", ("PS1", "PlayStation")),
    "ps2": ("PlayStation 2", "pcsx2", ("PS2",)),
    "gc": ("GameCube", "dolphin", ("GC",)),
    "wii": ("Wii", "dolphinW", ("Wii",)),
    "xbox": ("Xbox", "xemu", ("Xbox",)),
    "x360": ("Xbox 360", "xenia", ("Xbox 360",)),
}

# Which platform codes a ROM folder name points to (dolphin covers two consoles).
_FOLDER_HINTS = {"gamecube": "gc", "gc": "gc", "ngc": "gc", "wii": "wii",
                 "ps2": "ps2", "xbox360": "x360", "x360": "x360", "xbox": "xbox"}

USER_AGENT = "Mozilla/5.0 (EmuBridge recommender)"
VGC = "https://vgcollect.com"
CACHE_DIR = os.path.expanduser(getattr(config, "RECOMMEND_CACHE_DIR", ".emubridge_cache"))
RECOMMEND_COUNT = getattr(config, "RECOMMEND_COUNT", 10)
ONLINE = getattr(config, "RECOMMEND_ONLINE", True)

# ---- local AI (LM Studio) -------------------------------------------------------------
# Optional: a model running in LM Studio re-ranks the candidates and writes the
# "why" line. If LM Studio isn't installed/running, the normal scorer is used.
# All settings can be overridden in config.py; none are required.
LLM_ENABLED = getattr(config, "LLM_ENABLED", True)
LLM_URL = getattr(config, "LLM_URL", "http://localhost:1234/v1")
LLM_MODEL = getattr(config, "LLM_MODEL", "qwen2.5-7b-instruct")
LLM_AUTOSTART = getattr(config, "LLM_AUTOSTART", True)  # start server + load model via `lms`
LLM_TIMEOUT = getattr(config, "LLM_TIMEOUT", 90)

# ---- built-in catalog ------------------------------------------------------------
# (title, platform, rating 0-100, genres, tags)
# Ratings are approximate critic scores; tags describe what the game feels like.
_C = [
    # PlayStation 2
    ("Grand Theft Auto: San Andreas", "ps2", 95, "action,open world", "crime,driving,shooter,mature,story,sandbox"),
    ("Grand Theft Auto: Vice City", "ps2", 95, "action,open world", "crime,driving,shooter,mature,story,sandbox"),
    ("Metal Gear Solid 3: Snake Eater", "ps2", 91, "action,stealth", "story,cinematic,military,mature"),
    ("Metal Gear Solid 2: Sons of Liberty", "ps2", 96, "action,stealth", "story,cinematic,military,mature"),
    ("Shadow of the Colossus", "ps2", 91, "action,adventure", "atmospheric,boss,exploration,artistic"),
    ("Ico", "ps2", 90, "adventure,puzzle", "atmospheric,artistic,platformer"),
    ("God of War", "ps2", 94, "action,hack and slash", "mythology,combat,mature,cinematic,boss"),
    ("God of War II", "ps2", 93, "action,hack and slash", "mythology,combat,mature,cinematic,boss"),
    ("Okami", "ps2", 93, "action,adventure", "artistic,mythology,exploration,zelda-like"),
    ("Kingdom Hearts", "ps2", 85, "rpg,action", "disney,story,fantasy,combat"),
    ("Kingdom Hearts II", "ps2", 87, "rpg,action", "disney,story,fantasy,combat"),
    ("Final Fantasy X", "ps2", 92, "rpg", "turn-based,story,fantasy,jrpg"),
    ("Final Fantasy XII", "ps2", 92, "rpg", "story,fantasy,jrpg,exploration"),
    ("Dragon Quest VIII: Journey of the Cursed King", "ps2", 89, "rpg", "turn-based,fantasy,jrpg,exploration"),
    ("Persona 4", "ps2", 90, "rpg", "turn-based,jrpg,story,social"),
    ("Persona 3 FES", "ps2", 89, "rpg", "turn-based,jrpg,story,social"),
    ("Ratchet & Clank: Up Your Arsenal", "ps2", 91, "action,platformer", "shooter,sci-fi,humor,3d platformer,collectathon"),
    ("Ratchet & Clank: Going Commando", "ps2", 90, "action,platformer", "shooter,sci-fi,humor,3d platformer,collectathon"),
    ("Jak and Daxter: The Precursor Legacy", "ps2", 90, "platformer", "3d platformer,collectathon,humor,exploration"),
    ("Jak II", "ps2", 87, "platformer,action", "3d platformer,shooter,open world,driving"),
    ("Sly 2: Band of Thieves", "ps2", 88, "platformer,stealth", "3d platformer,humor,heist,cartoon"),
    ("Burnout 3: Takedown", "ps2", 93, "racing", "arcade racing,crash,driving,fast,multiplayer"),
    ("Burnout Revenge", "ps2", 90, "racing", "arcade racing,crash,driving,fast,multiplayer"),
    ("Need for Speed: Most Wanted", "ps2", 82, "racing", "arcade racing,driving,police,open world"),
    ("Need for Speed: Underground 2", "ps2", 82, "racing", "arcade racing,driving,tuning,open world"),
    ("Gran Turismo 4", "ps2", 89, "racing", "simulation,driving,cars"),
    ("Tony Hawk's Pro Skater 3", "ps2", 97, "sports,extreme sports", "skateboarding,arcade,multiplayer,tricks"),
    ("Tony Hawk's Underground", "ps2", 90, "sports,extreme sports", "skateboarding,arcade,story,tricks"),
    ("SSX 3", "ps2", 93, "sports,extreme sports", "snowboarding,arcade,tricks,open world"),
    ("SSX Tricky", "ps2", 92, "sports,extreme sports", "snowboarding,arcade,tricks,multiplayer"),
    ("Devil May Cry 3: Dante's Awakening", "ps2", 84, "action,hack and slash", "combat,stylish,boss,hard"),
    ("Resident Evil 4", "ps2", 96, "action,survival horror", "horror,shooter,third-person"),
    ("Silent Hill 2", "ps2", 89, "survival horror,adventure", "horror,atmospheric,story,psychological"),
    ("Tekken 5", "ps2", 88, "fighting", "multiplayer,arcade,competitive"),
    ("Soulcalibur II", "ps2", 92, "fighting", "multiplayer,arcade,weapons,competitive"),
    ("Guitar Hero II", "ps2", 92, "music,rhythm", "party,multiplayer,rock"),
    ("Katamari Damacy", "ps2", 86, "puzzle,action", "quirky,arcade,artistic,humor"),
    ("Prince of Persia: The Sands of Time", "ps2", 92, "action,platformer", "acrobatics,puzzle,story,combat"),
    ("Bully", "ps2", 87, "action,open world", "sandbox,humor,school,story"),
    ("Destroy All Humans!", "ps2", 81, "action,open world", "sci-fi,humor,sandbox,shooter"),
    ("The Simpsons: Hit & Run", "ps2", 78, "action,open world", "driving,humor,cartoon,collectathon"),
    ("LEGO Star Wars II: The Original Trilogy", "ps2", 84, "action,platformer", "lego,co-op,humor,collectathon,family"),
    ("LEGO Indiana Jones: The Original Adventures", "ps2", 77, "action,platformer", "lego,co-op,humor,collectathon,family"),
    ("Star Wars: Battlefront II", "ps2", 78, "shooter", "multiplayer,sci-fi,war,third-person"),
    ("TimeSplitters 2", "ps2", 90, "shooter", "fps,multiplayer,arcade,humor"),
    ("Black", "ps2", 78, "shooter", "fps,destruction,military"),
    ("Dark Cloud 2", "ps2", 87, "rpg,action", "dungeon crawler,crafting,jrpg"),
    ("Disgaea: Hour of Darkness", "ps2", 84, "rpg,strategy", "tactics,jrpg,humor,grind"),
    ("Mortal Kombat: Shaolin Monks", "ps2", 81, "action,beat 'em up", "co-op,combat,mature"),
    # GameCube
    ("The Legend of Zelda: The Wind Waker", "gc", 96, "action,adventure", "zelda-like,exploration,sailing,artistic,boss"),
    ("The Legend of Zelda: Twilight Princess", "gc", 96, "action,adventure", "zelda-like,exploration,fantasy,boss"),
    ("Metroid Prime", "gc", 97, "action,shooter", "exploration,sci-fi,fps,atmospheric,metroidvania"),
    ("Metroid Prime 2: Echoes", "gc", 92, "action,shooter", "exploration,sci-fi,fps,atmospheric,metroidvania"),
    ("Super Mario Sunshine", "gc", 92, "platformer", "3d platformer,collectathon,family"),
    ("Super Smash Bros. Melee", "gc", 92, "fighting", "party,multiplayer,competitive,nintendo"),
    ("Mario Kart: Double Dash!!", "gc", 87, "racing", "kart racing,party,multiplayer,family,arcade racing"),
    ("F-Zero GX", "gc", 89, "racing", "futuristic,fast,hard,arcade racing"),
    ("Paper Mario: The Thousand-Year Door", "gc", 87, "rpg", "turn-based,humor,story,nintendo"),
    ("Pikmin 2", "gc", 90, "strategy,puzzle", "exploration,real-time,nintendo"),
    ("Animal Crossing", "gc", 87, "simulation,life sim", "relaxing,social,family"),
    ("Luigi's Mansion", "gc", 78, "action,adventure", "spooky,puzzle,family,nintendo"),
    ("Tales of Symphonia", "gc", 86, "rpg,action", "jrpg,story,fantasy,co-op"),
    ("Skies of Arcadia Legends", "gc", 84, "rpg", "turn-based,jrpg,sailing,fantasy"),
    ("Eternal Darkness: Sanity's Requiem", "gc", 92, "survival horror,adventure", "horror,psychological,story,atmospheric"),
    ("Resident Evil (Remake)", "gc", 91, "survival horror", "horror,atmospheric,puzzle"),
    ("Star Wars Rogue Squadron II: Rogue Leader", "gc", 90, "shooter,flight", "sci-fi,space,arcade"),
    ("Viewtiful Joe", "gc", 93, "action,beat 'em up", "stylish,hard,2d,combat"),
    ("Sonic Adventure 2: Battle", "gc", 73, "platformer", "fast,3d platformer,multiplayer"),
    ("Mario Party 4", "gc", 70, "party", "multiplayer,family,board game,nintendo"),
    ("Kirby Air Ride", "gc", 61, "racing", "kart racing,party,multiplayer,family"),
    ("Fire Emblem: Path of Radiance", "gc", 85, "strategy,rpg", "tactics,turn-based,story,fantasy"),
    ("SSX On Tour", "gc", 82, "sports,extreme sports", "snowboarding,skiing,arcade,tricks"),
    # Wii
    ("Super Mario Galaxy", "wii", 97, "platformer", "3d platformer,space,collectathon,family"),
    ("Super Mario Galaxy 2", "wii", 97, "platformer", "3d platformer,space,collectathon,family"),
    ("The Legend of Zelda: Skyward Sword", "wii", 93, "action,adventure", "zelda-like,exploration,fantasy,motion"),
    ("Xenoblade Chronicles", "wii", 92, "rpg", "jrpg,open world,exploration,story"),
    ("Metroid Prime 3: Corruption", "wii", 90, "action,shooter", "exploration,sci-fi,fps,metroidvania"),
    ("Mario Kart Wii", "wii", 82, "racing", "kart racing,party,multiplayer,family,arcade racing"),
    ("Super Smash Bros. Brawl", "wii", 93, "fighting", "party,multiplayer,competitive,nintendo"),
    ("Donkey Kong Country Returns", "wii", 87, "platformer", "2d,hard,co-op,family"),
    ("New Super Mario Bros. Wii", "wii", 87, "platformer", "2d,co-op,party,family"),
    ("Kirby's Return to Dream Land", "wii", 77, "platformer", "2d,co-op,family,cartoon"),
    ("Punch-Out!!", "wii", 86, "sports,fighting", "boxing,arcade,hard"),
    ("No More Heroes", "wii", 83, "action,hack and slash", "stylish,humor,mature,open world"),
    ("Okami (Wii)", "wii", 90, "action,adventure", "artistic,mythology,exploration,zelda-like"),
    ("Resident Evil 4: Wii Edition", "wii", 91, "action,survival horror", "horror,shooter,third-person,motion"),
    ("Wii Sports Resort", "wii", 80, "sports,party", "motion,family,multiplayer"),
    ("Monster Hunter Tri", "wii", 84, "action,rpg", "co-op,boss,crafting,grind"),
    ("The Last Story", "wii", 81, "rpg,action", "jrpg,story,fantasy"),
    ("LEGO Star Wars: The Complete Saga", "wii", 80, "action,platformer", "lego,co-op,humor,collectathon,family"),
    ("Excite Truck", "wii", 79, "racing", "arcade racing,offroad,motion,fast"),
    # Xbox
    ("Halo: Combat Evolved", "xbox", 97, "shooter", "fps,sci-fi,multiplayer,co-op,story"),
    ("Halo 2", "xbox", 95, "shooter", "fps,sci-fi,multiplayer,co-op,story"),
    ("Star Wars: Knights of the Old Republic", "xbox", 93, "rpg", "sci-fi,story,choices,space"),
    ("Fable", "xbox", 85, "rpg,action", "fantasy,choices,open world,humor"),
    ("Jade Empire", "xbox", 89, "rpg,action", "martial arts,story,choices,fantasy"),
    ("Ninja Gaiden Black", "xbox", 94, "action,hack and slash", "hard,combat,stylish,boss"),
    ("Jet Set Radio Future", "xbox", 88, "action,extreme sports", "skating,tricks,stylish,music,arcade"),
    ("Project Gotham Racing 2", "xbox", 90, "racing", "driving,cars,arcade racing"),
    ("Forza Motorsport", "xbox", 92, "racing", "simulation,driving,cars"),
    ("Burnout 3: Takedown (Xbox)", "xbox", 94, "racing", "arcade racing,crash,driving,fast,multiplayer"),
    ("Tom Clancy's Splinter Cell: Chaos Theory", "xbox", 94, "action,stealth", "military,story,co-op"),
    ("Psychonauts", "xbox", 86, "platformer,adventure", "3d platformer,humor,psychological,collectathon"),
    ("Conker: Live & Reloaded", "xbox", 83, "platformer,action", "humor,mature,3d platformer,multiplayer"),
    ("Crimson Skies: High Road to Revenge", "xbox", 88, "shooter,flight", "arcade,multiplayer,pulp"),
    ("The Elder Scrolls III: Morrowind", "xbox", 89, "rpg,open world", "fantasy,exploration,sandbox"),
    ("Tony Hawk's Pro Skater 2x", "xbox", 82, "sports,extreme sports", "skateboarding,arcade,tricks,multiplayer"),
    ("Mercenaries: Playground of Destruction", "xbox", 84, "action,open world", "shooter,destruction,military,sandbox"),
    ("Panzer Dragoon Orta", "xbox", 90, "shooter", "on-rails,sci-fi,arcade,atmospheric"),
    ("Dead or Alive 3", "xbox", 87, "fighting", "multiplayer,arcade,competitive"),
    # Xbox 360
    ("Red Dead Redemption", "x360", 95, "action,open world", "western,story,shooter,mature,sandbox"),
    ("Grand Theft Auto IV", "x360", 98, "action,open world", "crime,driving,shooter,mature,story,sandbox"),
    ("Mass Effect 2", "x360", 96, "rpg,shooter", "sci-fi,story,choices,space,third-person"),
    ("BioShock", "x360", 96, "shooter", "fps,atmospheric,story,horror"),
    ("Halo 3", "x360", 94, "shooter", "fps,sci-fi,multiplayer,co-op,story"),
    ("Halo: Reach", "x360", 91, "shooter", "fps,sci-fi,multiplayer,co-op,story"),
    ("Gears of War 2", "x360", 93, "shooter", "third-person,co-op,multiplayer,mature,military"),
    ("Portal 2", "x360", 95, "puzzle", "first-person,humor,co-op,sci-fi"),
    ("The Orange Box", "x360", 96, "shooter,puzzle", "fps,sci-fi,story,multiplayer"),
    ("Batman: Arkham City", "x360", 94, "action,adventure", "open world,combat,stealth,superhero,story"),
    ("Batman: Arkham Asylum", "x360", 92, "action,adventure", "combat,stealth,superhero,story,metroidvania"),
    ("The Elder Scrolls V: Skyrim", "x360", 96, "rpg,open world", "fantasy,exploration,sandbox"),
    ("Fallout 3", "x360", 93, "rpg,shooter", "open world,post-apocalyptic,exploration,choices"),
    ("Fallout: New Vegas", "x360", 84, "rpg,shooter", "open world,post-apocalyptic,choices,western"),
    ("Burnout Paradise", "x360", 88, "racing", "arcade racing,crash,open world,driving,fast"),
    ("Forza Horizon", "x360", 85, "racing", "arcade racing,open world,driving,cars"),
    ("Forza Motorsport 4", "x360", 91, "racing", "simulation,driving,cars"),
    ("Need for Speed: Hot Pursuit", "x360", 88, "racing", "arcade racing,police,driving,fast"),
    ("Skate 3", "x360", 80, "sports,extreme sports", "skateboarding,tricks,open world,sandbox,multiplayer"),
    ("Skate 2", "x360", 83, "sports,extreme sports", "skateboarding,tricks,open world,sandbox"),
    ("Tony Hawk's Pro Skater HD", "x360", 71, "sports,extreme sports", "skateboarding,arcade,tricks"),
    ("Castle Crashers", "x360", 85, "action,beat 'em up", "co-op,2d,humor,cartoon,party,multiplayer"),
    ("Scott Pilgrim vs. the World: The Game", "x360", 77, "action,beat 'em up", "co-op,2d,retro,humor,party"),
    ("Limbo", "x360", 90, "puzzle,platformer", "2d,atmospheric,artistic,dark"),
    ("Braid", "x360", 93, "puzzle,platformer", "2d,artistic,time"),
    ("Shadow Complex", "x360", 88, "action,platformer", "metroidvania,2d,sci-fi,shooter"),
    ("Rock Band 3", "x360", 93, "music,rhythm", "party,multiplayer,rock"),
    ("Left 4 Dead 2", "x360", 89, "shooter", "fps,co-op,horror,zombies,multiplayer"),
    ("Dead Rising", "x360", 85, "action,open world", "zombies,sandbox,humor,horror"),
    ("Saints Row: The Third", "x360", 84, "action,open world", "crime,humor,driving,shooter,sandbox"),
    ("Just Cause 2", "x360", 84, "action,open world", "destruction,sandbox,shooter,driving"),
    ("Borderlands 2", "x360", 89, "shooter,rpg", "fps,co-op,loot,humor,sci-fi"),
    ("Dark Souls", "x360", 89, "rpg,action", "hard,boss,fantasy,exploration,combat"),
    ("Banjo-Kazooie: Nuts & Bolts", "x360", 79, "platformer,racing", "humor,vehicles,collectathon,sandbox"),
    ("Viva Pinata", "x360", 84, "simulation,life sim", "relaxing,family,cartoon"),
    ("LEGO Batman: The Videogame", "x360", 75, "action,platformer", "lego,co-op,humor,collectathon,family,superhero"),
    ("Street Fighter IV", "x360", 94, "fighting", "multiplayer,arcade,competitive,2d"),
    ("Minecraft: Xbox 360 Edition", "x360", 82, "sandbox,survival", "crafting,exploration,co-op,family"),
]


@dataclass
class CatalogGame:
    title: str
    platform: str
    rating: int
    genres: Tuple[str, ...]
    tags: Tuple[str, ...]

    @property
    def console(self) -> str:
        return PLATFORMS[self.platform][0]


CATALOG: List[CatalogGame] = [
    CatalogGame(t, p, r, tuple(g.split(",")), tuple(x.split(","))) for t, p, r, g, x in _C
]


# ---- title matching ---------------------------------------------------------------
def norm(title: str) -> str:
    """Comparable form of a title: lowercase, no region tags, punctuation or 'the'."""
    t = re.sub(r"[\(\[].*?[\)\]]", " ", title.lower())
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"\b(the|a|an)\b", " ", t)
    return " ".join(t.split())


def similarity(a: str, b: str) -> float:
    na, nb = norm(a), norm(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return difflib.SequenceMatcher(None, na, nb).ratio()


def find_in_catalog(title: str, platforms: Sequence[str], cutoff: float = 0.82) -> Optional[CatalogGame]:
    best, best_s = None, cutoff
    for c in CATALOG:
        if c.platform not in platforms:
            continue
        s = similarity(title, c.title)
        if s > best_s:
            best, best_s = c, s
    return best


def platforms_for_game(game) -> List[str]:
    """Platform codes a library game could belong to."""
    codes = [code for code, (_, emu, _) in PLATFORMS.items() if emu == game.emulator]
    if len(codes) > 1:  # dolphin: GameCube or Wii - use the folder name if it tells us
        parts = [p.lower() for p in re.split(r"[\\/]", game.path)]
        for p in reversed(parts[:-1]):
            if p in _FOLDER_HINTS and _FOLDER_HINTS[p] in codes:
                return [_FOLDER_HINTS[p]]
    return codes


def supported_platforms() -> List[str]:
    return [code for code, (_, emu, _) in PLATFORMS.items() if emu in config.EMULATORS]


# ---- VGCollect (live, cached) --------------------------------------------------------
class Cache:
    def __init__(self, path: str) -> None:
        self.path = path
        self.lock = threading.Lock()
        try:
            with open(path) as fh:
                self.data = json.load(fh)
        except (OSError, ValueError):
            self.data = {}

    def get(self, key):
        with self.lock:
            return self.data.get(key)

    def set(self, key, value) -> None:
        with self.lock:
            self.data[key] = value
            try:
                os.makedirs(os.path.dirname(self.path), exist_ok=True)
                with open(self.path, "w") as fh:
                    json.dump(self.data, fh, indent=1)
            except OSError:
                pass


_cache = Cache(os.path.join(CACHE_DIR, "vgcollect.json"))


def _fetch(url: str, timeout: float = 8.0) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


_ITEM_RE = re.compile(
    r'id="item_(\d+)".*?<div class="item-platform">.*?</i>\s*([^<]+)</a>(.*?)</div>'
    r'.*?<div class="item-name">\s*<a[^>]*>([^<]+)</a>', re.S)


def search_url(title: str) -> str:
    return f"{VGC}/search/{urllib.parse.quote(norm(title) or title)}"


def vgcollect_lookup(title: str, platform: str) -> Optional[dict]:
    """Find a game on VGCollect. Returns {id, url, title, cover, genre} or None.

    Prefers the North American official release, then Europe, then anything.
    Results (including misses) are cached so each game is looked up once.
    """
    key = f"{platform}|{norm(title)}"
    hit = _cache.get(key)
    if hit and hit.get("id"):
        return hit
    if hit is not None and time.time() - hit.get("missed", 0) < 7 * 86400:
        return None  # not found recently - retry after a week
    if not ONLINE:
        return None
    prefixes = tuple(f"{label}{suffix}" for label in PLATFORMS[platform][2]
                     for suffix in (" [", " Digital ["))
    try:
        page = _fetch(search_url(title)).decode("utf-8", "replace")
    except Exception:
        return None  # offline: don't cache, try again next time
    best, best_score = None, 0.0
    for item_id, plat, extra, name in _ITEM_RE.findall(page):
        plat = html.unescape(plat).strip()
        if not plat.startswith(prefixes):
            continue
        score = similarity(title, html.unescape(name))
        if score < 0.75:
            continue
        score += 0.05 if "[NA]" in plat else 0.03 if "[EU]" in plat else 0
        score += 0.02 if "Official" in extra else 0
        score -= 0.04 if "Digital" in plat else 0  # boxed release first, download-only as backup
        if score > best_score:
            best_score, best = score, (item_id, html.unescape(name).strip())
    if not best:
        _cache.set(key, {"missed": time.time()})
        return None
    item_id, name = best
    info = {"id": item_id, "url": f"{VGC}/item/{item_id}", "title": name,
            "cover": f"{VGC}/images/front-box-art/{item_id}.jpg", "genre": ""}
    try:
        item = _fetch(info["url"]).decode("utf-8", "replace")
        text = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", item))
        m = re.search(r"Genre:\s*([A-Za-z0-9 '&/,-]+?)\s+(?:Style|Developer|Publisher|Rating|Release|Barcode|Item Number|Also)", text)
        if m:
            info["genre"] = m.group(1).strip().lower()
    except Exception:
        pass
    _cache.set(key, info)
    return info


def cover_path(url: str) -> Optional[str]:
    """Download a box-art image into the cache (once). Returns the file path or None."""
    if not url:
        return None
    folder = os.path.join(CACHE_DIR, "covers")
    path = os.path.join(folder, hashlib.sha1(url.encode()).hexdigest()[:16] + os.path.splitext(url)[1][:5])
    if os.path.exists(path):
        return path if os.path.getsize(path) > 0 else None
    if not ONLINE:
        return None
    try:
        data = _fetch(url)
    except Exception:
        return None
    os.makedirs(folder, exist_ok=True)
    if len(data) < 1500:  # VGCollect's "no art" placeholder / errors
        data = b""
    with open(path, "wb") as fh:
        fh.write(data)
    return path if data else None


# ---- scoring ------------------------------------------------------------------------
@dataclass
class Recommendation:
    title: str
    console: str
    platform: str
    rating: int
    reason: str
    url: str = ""          # VGCollect item page (or search page until found)
    cover_url: str = ""
    cover_file: Optional[str] = None
    score: float = 0.0


def _weight(game) -> float:
    """How much a game counts toward your taste. Uses play time if the history
    has it ("play_time" seconds), otherwise number of launches."""
    secs = getattr(game, "play_time", 0) or 0
    if secs:
        return secs / 3600.0 + 0.5
    return float(getattr(game, "play_count", 0) or 0)


def build_profile(games) -> Tuple[Dict[str, float], List[Tuple[str, float]], List[CatalogGame]]:
    """Returns (feature weights, top played (title, weight), matched catalog games)."""
    played = sorted((g for g in games if _weight(g) > 0), key=_weight, reverse=True)[:15]
    feats: Dict[str, float] = {}
    matched: List[CatalogGame] = []
    top: List[Tuple[str, float]] = []
    for g in played:
        w = _weight(g)
        plats = platforms_for_game(g)
        c = find_in_catalog(g.title, plats)
        f: List[str] = []
        if c:
            matched.append(c)
            f = [f"g:{x}" for x in c.genres] + [f"t:{x}" for x in c.tags]
        if not c or ONLINE:
            info = vgcollect_lookup(g.title, plats[0]) if plats else None
            if info and info.get("genre"):
                f += [f"g:{x.strip()}" for x in re.split(r"[/,]", info["genre"]) if x.strip()]
        if not f:
            continue
        top.append((g.title, w))
        for x in set(f):
            k = 1.5 if x.startswith("g:") else 0.3 if x[2:] in GENERIC else 1.0
            feats[x] = feats.get(x, 0.0) + w * k
    return feats, top, matched


# Tags almost every game has - they count for little when matching taste.
GENERIC = {"multiplayer", "co-op", "story", "family", "arcade", "combat", "mature",
           "humor", "exploration", "fantasy", "sci-fi", "party", "competitive"}


def _owned(games, platforms) -> set:
    """Catalog games you already have - on any console (no re-buying ports)."""
    owned = set()
    for g in games:
        for c in CATALOG:
            if similarity(g.title, c.title) >= 0.86:
                owned.add(id(c))
    return owned


def recommend(games, count: int = RECOMMEND_COUNT) -> Tuple[List[Recommendation], str]:
    """Pure scoring step (no images). Returns (recommendations, heading)."""
    plats = supported_platforms()
    owned = _owned(games, plats)
    pool = [c for c in CATALOG if c.platform in plats and id(c) not in owned]
    feats, top, matched = build_profile(games)

    if not feats:
        heading = ("Top rated on your consoles - play some games to get personal picks"
                   if not any(_weight(g) for g in games) else
                   "Top rated on your consoles - your games weren't found in the database")
        best = sorted(pool, key=lambda c: (-c.rating, c.title))
        best = _spread(best, count, lambda c: c.platform)
        return [Recommendation(c.title, c.console, c.platform, c.rating,
                               f"Rated {c.rating}/100 on {c.console}", url=search_url(c.title))
                for c in best], heading

    total = sum(feats.values()) or 1.0
    matched_ids = {id(c) for c in matched}
    scored = []
    for c in pool:
        if id(c) in matched_ids:
            continue
        keys = [f"g:{x}" for x in c.genres] + [f"t:{x}" for x in c.tags]
        hits = [(feats[k], k) for k in keys if k in feats]
        if not hits:
            continue
        fit = sum(w for w, _ in hits) / total / (len(keys) ** 0.35)
        score = fit + (c.rating - 70) / 600.0
        because = _because(c, matched, top)
        shared = [k[2:] for _, k in sorted(hits, reverse=True)[:2]]
        reason = f"Because you play {because}" if because else f"Matches: {', '.join(shared)}"
        scored.append(Recommendation(c.title, c.console, c.platform, c.rating, reason,
                                     url=search_url(c.title), score=score))
    scored.sort(key=lambda r: -r.score)
    picks = _spread(scored, count, lambda r: r.reason)
    if len(picks) < count:  # top up with highly rated games
        have = {p.title for p in picks}
        for c in sorted(pool, key=lambda c: -c.rating):
            if len(picks) >= count:
                break
            if c.title not in have and id(c) not in matched_ids:
                picks.append(Recommendation(c.title, c.console, c.platform, c.rating,
                                            f"Rated {c.rating}/100 on {c.console}", url=search_url(c.title)))
    names = ", ".join(t for t, _ in top[:3])
    return picks, f"Picked for you from: {names}"


def _because(c: CatalogGame, matched: List[CatalogGame], top) -> str:
    best, best_n = "", 1
    for m in matched:
        n = len((set(c.tags) & set(m.tags)) - GENERIC) + 2 * len(set(c.genres) & set(m.genres))
        if n > best_n:
            best, best_n = m.title, n
    return best


def _spread(items, count, key):
    """Take the best `count` items but avoid more than 3 in a row sharing a key."""
    out, seen = [], {}
    for it in items:
        k = key(it)
        if seen.get(k, 0) < 3:
            out.append(it)
            seen[k] = seen.get(k, 0) + 1
        if len(out) == count:
            return out
    for it in items:  # not enough variety: fill the rest in order
        if len(out) == count:
            break
        if it not in out:
            out.append(it)
    return out


# ---- local AI re-ranking -----------------------------------------------------------------
def _llm_get(path: str, timeout: float = 2.0):
    with urllib.request.urlopen(LLM_URL + path, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _lms_cmd() -> Optional[str]:
    """Find LM Studio's `lms` command-line tool."""
    import shutil
    exe = shutil.which("lms")
    if exe:
        return exe
    for cand in ("~/.lmstudio/bin/lms", "~/.lmstudio/bin/lms.exe", "~/.cache/lm-studio/bin/lms"):
        cand = os.path.expanduser(cand)
        if os.path.exists(cand):
            return cand
    return None


def llm_ready(status=None) -> bool:
    """True when LM Studio answers with the model available. Starts it if allowed."""
    if not LLM_ENABLED:
        return False
    try:
        _llm_get("/models")
        return True
    except Exception:
        pass
    if not LLM_AUTOSTART:
        return False
    lms = _lms_cmd()
    if not lms:
        return False
    import subprocess
    try:
        if status:
            status("Starting local AI (LM Studio)...")
        subprocess.run([lms, "server", "start"], capture_output=True, timeout=30)
        if status:
            status(f"Loading {LLM_MODEL}... (first time can take a minute)")
        subprocess.run([lms, "load", LLM_MODEL, "-y"], capture_output=True, timeout=180)
        _llm_get("/models", timeout=5)
        return True
    except Exception:
        return False


def llm_rerank(games, candidates: List[Recommendation], count: int) -> Optional[List[Recommendation]]:
    """Ask the local model to choose `count` games from `candidates` and explain each.
    Returns None on any problem so the caller keeps the normal picks."""
    played = sorted((g for g in games if _weight(g) > 0), key=_weight, reverse=True)[:15]
    history = "\n".join(f"- {g.title} ({_weight(g):.1f})" for g in played) or "- (no play history yet)"
    by_title = {c.title: c for c in candidates}
    lines = []
    for c in candidates:
        cg = next((x for x in CATALOG if x.title == c.title), None)
        tags = ", ".join(cg.genres + cg.tags) if cg else ""
        lines.append(f"- {c.title} | {c.console} | {c.rating}/100 | {tags}")
    prompt = (
        "You recommend retro console games. Player's most played games "
        "(number = hours or launches):\n" + history +
        f"\n\nChoose the {count} best games for this player ONLY from this list "
        "(title | console | rating | tags):\n" + "\n".join(lines) +
        "\n\nFavor variety and real similarity in feel. For each pick, write a short "
        "reason (max 12 words) that mentions a game they played when possible. "
        "Copy titles exactly."
    )
    schema = {"type": "object", "properties": {"picks": {"type": "array", "items": {
        "type": "object", "properties": {"title": {"type": "string", "enum": list(by_title)},
                                         "reason": {"type": "string"}},
        "required": ["title", "reason"]}}}, "required": ["picks"]}
    body = json.dumps({
        "model": LLM_MODEL, "temperature": 0.4,
        "messages": [{"role": "user", "content": prompt}],
        "response_format": {"type": "json_schema",
                            "json_schema": {"name": "picks", "strict": True, "schema": schema}},
    }).encode("utf-8")
    try:
        req = urllib.request.Request(LLM_URL + "/chat/completions", data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=LLM_TIMEOUT) as r:
            content = json.loads(r.read().decode("utf-8"))["choices"][0]["message"]["content"]
        m = re.search(r"\{.*\}", content, re.S)
        picks = json.loads(m.group(0) if m else content)["picks"]
    except Exception:
        return None
    out, seen = [], set()
    for p in picks:
        c = by_title.get(str(p.get("title", "")).strip())
        if not c or c.title in seen:
            continue
        seen.add(c.title)
        reason = str(p.get("reason", "")).strip()[:90]
        if reason:
            c.reason = reason
        out.append(c)
        if len(out) == count:
            break
    if len(out) < max(3, count // 2):
        return None
    for c in candidates:  # top up if the model returned too few
        if len(out) >= count:
            break
        if c.title not in seen:
            out.append(c)
    return out


# ---- background worker ----------------------------------------------------------------
class RecommendationJob:
    """Runs recommend() + VGCollect lookups + cover downloads off the UI thread.

    The UI polls .items / .heading / .done every frame; items gain .url and
    .cover_file as they arrive.
    """

    def __init__(self, games) -> None:
        self.games = list(games)
        self.items: List[Recommendation] = []
        self.heading = "Finding games you might like..."
        self.status = "Looking at your play history..."
        self.done = False
        self.version = 0  # bumps whenever something visible changes
        threading.Thread(target=self._run, daemon=True).start()

    def _bump(self) -> None:
        self.version += 1

    def _set_status(self, text: str) -> None:
        self.status = text
        self._bump()

    def _run(self) -> None:
        try:
            items, heading = recommend(self.games)
            self.items, self.heading = items, heading
            self._bump()
            if llm_ready(self._set_status):
                self.status = "Local AI is picking games for you..."
                self._bump()
                pool, _ = recommend(self.games, count=RECOMMEND_COUNT * 4)
                ai = llm_rerank(self.games, pool, RECOMMEND_COUNT)
                if ai:
                    items = ai
                    self.items, self.heading = items, heading + "  (AI picks)"
            self.status = "Fetching box art from VGCollect..."
            self._bump()
            for r in items:
                info = vgcollect_lookup(r.title, r.platform)
                if info:
                    r.url, r.cover_url = info["url"], info["cover"]
                    r.cover_file = cover_path(info["cover"])
                self._bump()
            self.status = "A: open on VGCollect   Y: refresh   B: back"
        except Exception as exc:  # never take the app down
            self.status = f"Recommendations failed: {exc}"
        self.done = True
        self._bump()


