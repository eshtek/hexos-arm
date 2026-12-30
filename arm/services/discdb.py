"""Identify a disc with TheDiscDB (https://thediscdb.com).

TheDiscDB is a community database of optical discs. It knows a disc by a
fingerprint of its contents, so a match is the disc itself and not a guess
from its label. A match says which film or series the disc holds, and what
each title on it is: the main film, an episode with its season and number,
or an extra.

One request is made per disc. It carries the disc's fingerprint and nothing
else. No key is needed.

The fingerprints are TheDiscDB's own, from its source at
https://github.com/TheDiscDb/web (code/TheDiscDb.Core/DiscHash):

- The disc id of a Blu-ray or 4K disc is the SHA-1 of ``AACS/Unit_Key_RO.inf``.
- The disc id of a DVD is the MD5 libdvdread computes over its IFO files.
- The content hash is the MD5 of the sizes of the disc's stream files. Older
  entries in the database only have this one.
"""
import dataclasses
import hashlib
import json
import logging
import os
import re
import struct

import requests

import arm.config.config as cfg

API_URL = "https://thediscdb.com/api"
LOOKUP_TIMEOUT = 15
DVD_ID_MAX_FILES = 10
_DVD_TITLE_SET_COUNT_OFFSET = 0x3E

# What TheDiscDB calls a title that is the film or an episode. Every other
# kind (Extra, Trailer, Featurette, Interview, DeletedScene, Other) is an extra.
KIND_MAIN_MOVIE = "MainMovie"
KIND_EPISODE = "Episode"

_VIDEO_TYPES = {"movie": "movie", "series": "series"}


@dataclasses.dataclass
class DiscTitle:
    """One title of a disc as TheDiscDB lists it."""
    index: int
    source_file: str = ""
    seconds: int = 0
    size: int = 0
    kind: str | None = None
    name: str | None = None
    season: int | None = None
    episode: int | None = None


@dataclasses.dataclass
class DiscMatch:
    """What TheDiscDB knows about a disc."""
    title: str
    year: str = ""
    video_type: str | None = None
    imdb_id: str = ""
    tmdb_id: str = ""
    release: str = ""
    disc_name: str = ""
    disc_number: int | None = None
    titles: list[DiscTitle] = dataclasses.field(default_factory=list)

    def to_json(self) -> str:
        return json.dumps(dataclasses.asdict(self))

    @classmethod
    def from_json(cls, text):
        """The match stored on a job, or None when there is none or it can't be read."""
        if not text:
            return None
        try:
            data = json.loads(text)
            titles = [DiscTitle(**t) for t in data.pop("titles", [])]
            return cls(titles=titles, **data)
        except (TypeError, ValueError):
            logging.warning("The stored TheDiscDB match could not be read. It is ignored.")
            return None

    @property
    def season(self) -> int | None:
        """The season, when every episode on the disc is from the same one."""
        seasons = {t.season for t in self.titles if t.kind == KIND_EPISODE and t.season is not None}
        return seasons.pop() if len(seasons) == 1 else None


def enabled() -> bool:
    """Whether discs are looked up in TheDiscDB. On unless the setting says no."""
    value = cfg.arm_config.get("DISCDB_LOOKUP", True)
    if isinstance(value, str):
        return value.strip().lower() not in ("false", "0", "no", "off", "")
    return bool(value)


# -- Fingerprints -----------------------------------------------------------

def _child(folder, name):
    """A direct child of ``folder`` by name, whatever case the mount shows it in."""
    try:
        for entry in os.listdir(folder):
            if entry.lower() == name.lower():
                return os.path.join(folder, entry)
    except OSError:
        pass
    return None


def _path(root, *parts):
    """A path under ``root``, matched without regard to case. None when it isn't there."""
    current = root
    for part in parts:
        current = _child(current, part)
        if current is None:
            return None
    return current


def _read(path):
    with open(path, "rb") as handle:
        return handle.read()


def aacs_disc_id(root) -> str | None:
    """The disc id of a Blu-ray or 4K disc: SHA-1 of AACS/Unit_Key_RO.inf, 40 hex characters."""
    for parts in (("AACS", "Unit_Key_RO.inf"), ("AACS", "DUPLICATE", "Unit_Key_RO.inf")):
        path = _path(root, *parts)
        if path and os.path.isfile(path):
            return hashlib.sha1(_read(path), usedforsecurity=False).hexdigest().upper()
    return None


def dvd_disc_id(root) -> str | None:
    """The disc id of a DVD, as libdvdread's DVDDiscID() computes it. 32 hex characters.

    MD5 over VIDEO_TS.IFO and then VTS_01_0.IFO, VTS_02_0.IFO and so on. The
    number of title sets is read from VIDEO_TS.IFO. At most ten files are
    hashed, and a missing one is skipped.
    """
    main = _path(root, "VIDEO_TS", "VIDEO_TS.IFO")
    if not main or not os.path.isfile(main):
        return None
    data = _read(main)
    if len(data) < _DVD_TITLE_SET_COUNT_OFFSET + 2:
        return None
    files = int.from_bytes(data[_DVD_TITLE_SET_COUNT_OFFSET:_DVD_TITLE_SET_COUNT_OFFSET + 2], "big") + 1
    digest = hashlib.md5(usedforsecurity=False)
    digest.update(data)
    for number in range(1, min(files, DVD_ID_MAX_FILES)):
        ifo = _path(root, "VIDEO_TS", f"VTS_{number:02d}_0.IFO")
        if ifo and os.path.isfile(ifo):
            digest.update(_read(ifo))
    return digest.hexdigest().upper()


def content_hash(root) -> str | None:
    """TheDiscDB's content hash: MD5 of the stream files' sizes. 32 hex characters.

    The files are the .m2ts files in BDMV/STREAM on a Blu-ray, and every file
    in VIDEO_TS on a DVD, in name order. Each size goes in as eight bytes,
    lowest byte first.
    """
    stream = _path(root, "BDMV", "STREAM")
    if stream and os.path.isdir(stream):
        folder, wanted = stream, lambda name: name.lower().endswith(".m2ts")
    else:
        folder, wanted = _path(root, "VIDEO_TS"), lambda name: True
    if not folder or not os.path.isdir(folder):
        return None
    names = sorted(
        (name for name in os.listdir(folder)
         if wanted(name) and os.path.isfile(os.path.join(folder, name))),
        key=str.upper,
    )
    if not names:
        return None
    digest = hashlib.md5(usedforsecurity=False)
    for name in names:
        digest.update(struct.pack("<q", os.path.getsize(os.path.join(folder, name))))
    return digest.hexdigest().upper()


def fingerprints(root) -> list[tuple[str, str]]:
    """The lookups to try for a mounted disc, most exact first: (endpoint, value)."""
    found = []
    disc_id = aacs_disc_id(root) or dvd_disc_id(root)
    if disc_id:
        found.append(("discid", disc_id))
    sizes = content_hash(root)
    if sizes:
        found.append(("dischash", sizes))
    return found


# -- Lookup -----------------------------------------------------------------

def _seconds(duration) -> int:
    """'1:11:33' as seconds. 0 when it can't be read."""
    try:
        parts = [int(p) for p in str(duration).split(":")]
    except ValueError:
        return 0
    total = 0
    for part in parts:
        total = total * 60 + part
    return total


def _number(value) -> int | None:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def parse(payload) -> DiscMatch | None:
    """Turn an answer from TheDiscDB into a DiscMatch.

    The disc id lookup answers with a list, because one pressing can be sold
    in several products. They hold the same film or series, so the first is
    used. The content hash lookup answers with one entry.
    """
    entry = payload[0] if isinstance(payload, list) and payload else payload
    if not isinstance(entry, dict):
        return None
    media = entry.get("media") or {}
    title = str(media.get("title") or "").strip()
    if not title:
        return None
    ids = media.get("external_ids") or {}
    disc = entry.get("disc") or {}
    titles = []
    for raw in entry.get("titles") or []:
        index = _number(raw.get("index"))
        if index is None:
            continue
        item = raw.get("item") or {}
        titles.append(DiscTitle(
            index=index,
            source_file=str(raw.get("source_file") or ""),
            seconds=_seconds(raw.get("duration")),
            size=_number(raw.get("size")) or 0,
            kind=item.get("type") or None,
            name=item.get("title") or None,
            season=_number(item.get("season")),
            episode=_number(item.get("episode")),
        ))
    year = _number(media.get("year"))
    return DiscMatch(
        title=title,
        year=str(year) if year else "",
        video_type=_VIDEO_TYPES.get(str(media.get("type") or "").lower()),
        imdb_id=str(ids.get("imdb") or ""),
        tmdb_id=str(ids.get("tmdb") or ""),
        release=str((entry.get("release") or {}).get("title") or ""),
        disc_name=str(disc.get("name") or ""),
        disc_number=_number(disc.get("index")),
        titles=titles,
    )


def _user_agent() -> str:
    version = "unknown"
    try:
        with open(os.path.join(cfg.arm_config["INSTALLPATH"], "VERSION")) as handle:
            version = handle.read().strip() or version
    except (OSError, KeyError):
        pass
    return f"hexos-arm/{version}"


def fetch(lookups, timeout=LOOKUP_TIMEOUT) -> DiscMatch | None:
    """Ask TheDiscDB for the first of ``lookups`` it knows. None when it knows none.

    A network problem, or an answer that can't be read, is logged and counts
    as not known. The disc is then identified the way it was before.
    """
    for endpoint, value in lookups:
        url = f"{API_URL}/{endpoint}/{value}"
        try:
            response = requests.get(url, timeout=timeout, headers={"User-Agent": _user_agent()})
        except requests.RequestException as error:
            logging.warning("TheDiscDB could not be reached: %s", error)
            return None
        if response.status_code == 404:
            logging.info("TheDiscDB has no disc with %s %s", endpoint, value)
            continue
        if response.status_code != 200:
            logging.warning("TheDiscDB answered %s for %s %s", response.status_code, endpoint, value)
            continue
        try:
            match = parse(response.json())
        except ValueError:
            match = None
        if match:
            logging.info("TheDiscDB knows this disc (%s %s): %s (%s), %s, %s",
                         endpoint, value, match.title, match.year, match.release, match.disc_name)
            return match
        logging.warning("TheDiscDB's answer for %s %s could not be read", endpoint, value)
    return None


def lookup(root) -> DiscMatch | None:
    """Look a mounted disc up. None when it isn't known or can't be fingerprinted."""
    lookups = fingerprints(root)
    if not lookups:
        logging.info("No TheDiscDB fingerprint could be made for the disc at %s", root)
        return None
    return fetch(lookups)


# -- Applying a match -------------------------------------------------------

def job_values(match: DiscMatch) -> dict:
    """The job columns a match sets."""
    from arm_contracts import MediaMetadata
    from arm_contracts.enums import VideoType

    video_type = {"movie": VideoType.movie, "series": VideoType.series}.get(match.video_type)
    values = {
        "title": match.title,
        "title_auto": match.title,
        "hasnicetitle": True,
        "disc_match": match.to_json(),
        "media_metadata_auto": MediaMetadata(
            title=match.title,
            year=match.year or None,
            video_type=video_type,
            imdb_id=match.imdb_id or None,
        ).model_dump_json(),
    }
    if match.year:
        values.update({"year": match.year, "year_auto": match.year})
    if match.video_type:
        values.update({"video_type": match.video_type, "video_type_auto": match.video_type})
    if match.imdb_id:
        values.update({"imdb_id": match.imdb_id, "imdb_id_auto": match.imdb_id})
    if match.video_type == "series":
        values["multi_title"] = True
        if match.disc_number is not None:
            values["disc_number"] = match.disc_number
        if match.season is not None:
            values.update({"season": str(match.season), "season_auto": str(match.season)})
    return values


def identify(job, updater) -> bool:
    """Identify a mounted disc with TheDiscDB. True when it was known.

    ``updater(args, job)`` commits column changes on the job. Nothing here
    can fail the job: any problem is logged and the answer is False.
    """
    if not enabled():
        return False
    if not getattr(job, "mountpoint", None):
        return False
    try:
        match = lookup(job.mountpoint)
        if match is None:
            return False
        updater(job_values(match), job)
        return True
    except Exception as error:  # the lookup is an extra; the old way still works
        logging.warning("The TheDiscDB lookup failed: %s", error, exc_info=True)
        return False


def describe(job) -> str | None:
    """One line saying what TheDiscDB identified the job's disc as. None when it didn't."""
    match = DiscMatch.from_json(getattr(job, "disc_match", None))
    if match is None:
        return None
    name = f"{match.title} ({match.year})" if match.year else match.title
    return ", ".join(part for part in (name, match.release, match.disc_name) if part)


def _pair(tracks, titles):
    """Match scanned tracks to TheDiscDB's titles: {track: title}.

    A track and a title with the same number and the same size are the same
    title. When the numbers don't line up (the two scans dropped different
    titles), tracks and titles of one size are paired in number order, as
    long as there are as many of one as of the other.
    """
    by_index = {t.index: t for t in titles}
    pairs = {}
    for track in tracks:
        number = _number(track.track_number)
        title = by_index.get(number)
        if title is not None and title.size and title.size == (track.filesize or 0):
            pairs[track] = title
    if len(pairs) == len(tracks):
        return pairs

    taken = {id(t) for t in pairs.values()}
    left_tracks, left_titles = {}, {}
    for track in tracks:
        if track not in pairs and track.filesize:
            left_tracks.setdefault(track.filesize, []).append(track)
    for title in titles:
        if id(title) not in taken and title.size:
            left_titles.setdefault(title.size, []).append(title)
    for size, same_size in left_tracks.items():
        candidates = left_titles.get(size, [])
        if len(candidates) != len(same_size):
            continue
        same_size.sort(key=lambda t: _number(t.track_number) or 0)
        candidates.sort(key=lambda t: t.index)
        pairs.update(zip(same_size, candidates))
    return pairs


_COMMENTARY_RE = re.compile(r"commentary", re.IGNORECASE)


def _one_per_episode(episodes):
    """Of the tracks that hold the same episode, the one to keep, for each episode.

    A disc often has an episode twice: once plain and once with a commentary
    track. The plain one is kept. ``episodes`` is [(track, title)].
    """
    keep = {}
    for track, title in sorted(episodes, key=lambda pair: pair[1].index):
        key = (title.season, title.episode)
        current = keep.get(key)
        if current is None:
            keep[key] = (track, title)
        elif _COMMENTARY_RE.search(current[1].name or "") and not _COMMENTARY_RE.search(title.name or ""):
            keep[key] = (track, title)
    return {id(track) for track, _ in keep.values()}


def has_named_episodes(job) -> bool:
    """Whether the job's titles already carry episode numbers."""
    return any(getattr(t, "episode_number", None) for t in job.tracks)


def _sort_titles(job):
    """Sort a job's scanned titles with its TheDiscDB match.

    Returns (episodes, films, copies). ``episodes`` and ``films`` are
    [(track, title)] for the titles to keep. ``copies`` are the tracks that
    hold the same video as one of those:

    - A second copy of an episode (the commentary version).
    - A title with nothing known about it that is a copy of a named one.
      Discs carry the same video under several playlists.
    """
    match = DiscMatch.from_json(getattr(job, "disc_match", None))
    if match is None:
        return [], [], []
    tracks = list(job.tracks)
    pairs = _pair(tracks, match.titles)
    if not pairs:
        logging.warning(
            "TheDiscDB lists %d titles for this disc, but none match the %d scanned ones. "
            "Its title names are not used.", len(match.titles), len(tracks))
        return [], [], []

    all_episodes = [(tr, ti) for tr, ti in pairs.items() if ti.kind == KIND_EPISODE and ti.episode is not None]
    films = [(tr, ti) for tr, ti in pairs.items() if ti.kind == KIND_MAIN_MOVIE]
    kept = _one_per_episode(all_episodes)
    episodes = [(tr, ti) for tr, ti in all_episodes if id(tr) in kept]
    copies = [tr for tr, _ in all_episodes if id(tr) not in kept]
    named_sizes = {ti.size for _, ti in all_episodes + films}
    copies += [tr for tr, ti in pairs.items() if ti.kind is None and ti.size in named_sizes]
    return episodes, films, copies


def copies_of_named_titles(job) -> list:
    """The scanned titles that are copies of an episode or of the film. Changes nothing."""
    return _sort_titles(job)[2]


def apply_to_tracks(job) -> list:
    """Use the job's TheDiscDB match on its scanned titles.

    An episode gets its name and number. The main film is marked as the
    main feature. Titles TheDiscDB says nothing about are left alone.

    Returns the titles that are copies and should not be ripped. The caller
    turns them off, after the main feature setting has had its say, and commits.
    """
    episodes, films, copies = _sort_titles(job)
    for track, title in episodes:
        track.title = title.name
        track.episode_name = title.name
        track.episode_number = str(title.episode)
        logging.info("Title %s is season %s episode %s, %s",
                     track.track_number, title.season, title.episode, title.name)
    for track, _ in films:
        track.main_feature = True
        logging.info("Title %s is the film", track.track_number)
    for track in copies:
        logging.info("Title %s is a copy of a named title", track.track_number)
    return copies
