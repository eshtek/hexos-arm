"""Ripping sessions: what a session may set, and how it is applied to a job.

A session is a named profile a drive is set to. It has a kind (what the
drive is used for) and a small set of settings that replace the global ones
for every job it applies to. A session only applies to a disc that fits its
kind. Any other disc put in that drive is ripped as if no session were set.
"""
from __future__ import annotations

import logging

from arm.enums import AudioFormat, RipMethod, SpeedProfile

VIDEO_DISCS = ("dvd", "bluray", "bluray4k")

KIND_MOVIE = "movie"
KIND_SERIES = "series"
KIND_MUSIC = "music"
KIND_HOME_MOVIE = "home_movie"
KIND_ISO = "iso"

VIDEO_KINDS = (KIND_MOVIE, KIND_SERIES, KIND_HOME_MOVIE)
ALL_KINDS = (KIND_MOVIE, KIND_SERIES, KIND_MUSIC, KIND_HOME_MOVIE, KIND_ISO)

# What each kind is for, as the API hands it to the dashboard.
KINDS = {
    KIND_MOVIE: {
        "label": "Movie",
        "description": "Every video disc is ripped as a movie.",
        "disc_types": list(VIDEO_DISCS),
    },
    KIND_SERIES: {
        "label": "TV series",
        "description": "Every video disc is ripped as a TV series, one file per episode.",
        "disc_types": list(VIDEO_DISCS),
    },
    KIND_MUSIC: {
        "label": "Music",
        "description": "Audio CDs are ripped with this session's format.",
        "disc_types": ["music"],
    },
    KIND_HOME_MOVIE: {
        "label": "Home movie",
        "description": "Video discs are ripped with no title lookup. The disc's label is the title.",
        "disc_types": list(VIDEO_DISCS),
    },
    KIND_ISO: {
        "label": "Disc image",
        "description": "The whole disc is copied to one ISO file. Nothing is looked up or transcoded.",
        "disc_types": list(VIDEO_DISCS) + ["data"],
    },
}


class SessionError(ValueError):
    """A session's name, kind or settings are not valid."""


def _bool(value):
    if isinstance(value, bool):
        return value
    raise SessionError("must be true or false")


def _int_between(low, high):
    def check(value):
        if isinstance(value, bool) or not isinstance(value, (int, str)):
            raise SessionError(f"must be a whole number from {low} to {high}")
        try:
            number = int(value)
        except ValueError:
            raise SessionError(f"must be a whole number from {low} to {high}") from None
        if not low <= number <= high:
            raise SessionError(f"must be a whole number from {low} to {high}")
        return number
    return check


def _one_of(enum):
    values = tuple(member.value for member in enum)

    def check(value):
        text = str(value).lower()
        if text not in values:
            raise SessionError(f"must be one of {', '.join(values)}")
        return text
    return check


# The settings a session may replace: a check for the value, the kinds it
# makes sense for, and how the dashboard should draw it. Every key is a
# column of the per-job Config row that the ripper reads from job.config.
OVERRIDE_FIELDS = {
    "MAINFEATURE": {
        "check": _bool, "kinds": (KIND_MOVIE,), "type": "bool",
        "label": "Main feature only",
    },
    "MINLENGTH": {
        "check": _int_between(0, 99999), "kinds": VIDEO_KINDS, "type": "int", "min": 0, "max": 99999,
        "label": "Shortest title to rip (seconds)",
    },
    "MAXLENGTH": {
        "check": _int_between(1, 99999), "kinds": VIDEO_KINDS, "type": "int", "min": 1, "max": 99999,
        "label": "Longest title to rip (seconds)",
    },
    "RIPMETHOD": {
        "check": _one_of(RipMethod), "kinds": VIDEO_KINDS, "type": "choice",
        "choices": [m.value for m in RipMethod],
        "label": "Rip method",
    },
    "SKIP_TRANSCODE": {
        "check": _bool, "kinds": VIDEO_KINDS, "type": "bool",
        "label": "Skip transcoding",
    },
    "USE_DISC_LABEL_FOR_TV": {
        "check": _bool, "kinds": (KIND_SERIES,), "type": "bool",
        "label": "Name the folder after the disc label",
    },
    "GROUP_TV_DISCS_UNDER_SERIES": {
        "check": _bool, "kinds": (KIND_SERIES,), "type": "bool",
        "label": "Group discs under one series folder",
    },
    "AUDIO_FORMAT": {
        "check": _one_of(AudioFormat), "kinds": (KIND_MUSIC,), "type": "choice",
        "choices": [m.value for m in AudioFormat],
        "label": "Audio format",
    },
    "RIP_SPEED_PROFILE": {
        "check": _one_of(SpeedProfile), "kinds": (KIND_MUSIC,), "type": "choice",
        "choices": [m.value for m in SpeedProfile],
        "label": "Error correction",
    },
    "MANUAL_WAIT": {
        "check": _bool, "kinds": ALL_KINDS, "type": "bool",
        "label": "Wait for review before ripping",
    },
    "MANUAL_WAIT_TIME": {
        "check": _int_between(0, 86400), "kinds": ALL_KINDS, "type": "int", "min": 0, "max": 86400,
        "label": "Seconds to wait for review",
    },
}

# Config stores these two as text.
_TEXT_COLUMNS = ("MINLENGTH", "MAXLENGTH")

# The sessions a new database starts with. All of them can be edited or
# deleted. The migration that creates the table inserts the same rows.
DEFAULT_SESSIONS = (
    {"name": "Movie", "kind": KIND_MOVIE, "overrides": {},
     "description": "Rips every title on the disc as a movie."},
    {"name": "Movie, main feature only", "kind": KIND_MOVIE, "overrides": {"MAINFEATURE": True},
     "description": "Rips only the film and leaves the extras."},
    {"name": "TV series", "kind": KIND_SERIES, "overrides": {},
     "description": "Rips each episode to its own file."},
    {"name": "Music, FLAC", "kind": KIND_MUSIC, "overrides": {"AUDIO_FORMAT": "flac"},
     "description": "Rips audio CDs to lossless FLAC."},
    {"name": "Music, MP3", "kind": KIND_MUSIC, "overrides": {"AUDIO_FORMAT": "mp3"},
     "description": "Rips audio CDs to MP3."},
    {"name": "Home movie", "kind": KIND_HOME_MOVIE, "overrides": {"MINLENGTH": 0},
     "description": "Rips every title with no title lookup."},
    {"name": "Disc image", "kind": KIND_ISO, "overrides": {},
     "description": "Copies the whole disc to one ISO file."},
)


def options() -> dict:
    """The kinds and settings, in a form the dashboard can draw a form from."""
    fields = []
    for key, spec in OVERRIDE_FIELDS.items():
        field = {k: v for k, v in spec.items() if k != "check"}
        field["key"] = key
        field["kinds"] = list(spec["kinds"])
        fields.append(field)
    kinds = [{"kind": kind, **info} for kind, info in KINDS.items()]
    return {"kinds": kinds, "fields": fields}


def clean_overrides(kind: str, overrides) -> dict:
    """Check a session's settings against its kind and return them cleaned."""
    if overrides is None:
        return {}
    if not isinstance(overrides, dict):
        raise SessionError("overrides must be an object")
    cleaned = {}
    for key, value in overrides.items():
        spec = OVERRIDE_FIELDS.get(key)
        if spec is None:
            raise SessionError(f"{key} is not a setting a session can change")
        if kind not in spec["kinds"]:
            raise SessionError(f"{key} does not apply to a {KINDS[kind]['label']} session")
        if value is None:
            continue  # None means "use the global setting"
        try:
            cleaned[key] = spec["check"](value)
        except SessionError as error:
            raise SessionError(f"{key} {error}") from None
    low, high = cleaned.get("MINLENGTH"), cleaned.get("MAXLENGTH")
    if low is not None and high is not None and low > high:
        raise SessionError("MINLENGTH must not be greater than MAXLENGTH")
    return cleaned


def clean_session(body: dict, existing: dict | None = None) -> dict:
    """Check a create or update body and return the full, cleaned session.

    ``existing`` is the session being updated. Fields the body leaves out
    keep their value from it.
    """
    if not isinstance(body, dict):
        raise SessionError("Expected an object")
    merged = dict(existing or {})
    for key in ("name", "description", "kind", "overrides"):
        if key in body:
            merged[key] = body[key]

    name = str(merged.get("name") or "").strip()
    if not name:
        raise SessionError("A session needs a name")
    if len(name) > 100:
        raise SessionError("The name must be 100 characters or fewer")

    description = str(merged.get("description") or "").strip()
    if len(description) > 255:
        raise SessionError("The description must be 255 characters or fewer")

    kind = str(merged.get("kind") or "").strip().lower()
    if kind not in ALL_KINDS:
        raise SessionError(f"kind must be one of {', '.join(ALL_KINDS)}")

    return {
        "name": name,
        "description": description,
        "kind": kind,
        "overrides": clean_overrides(kind, merged.get("overrides")),
    }


def session_applies(kind: str, disctype: str | None) -> bool:
    """True when a disc of this type is one the session's kind is for."""
    info = KINDS.get(kind)
    return bool(info) and disctype in info["disc_types"]


def config_values(session) -> dict:
    """The Config columns a session sets, in the form Config stores them."""
    values = {}
    for key, value in session.get_overrides().items():
        if key not in OVERRIDE_FIELDS:
            continue  # a setting from a newer or older version; leave it out
        values[key] = str(value) if key in _TEXT_COLUMNS else value
    return values


def session_for_job(job):
    """The session a job runs under, or None."""
    session_id = getattr(job, "session_id", None)
    if isinstance(session_id, bool) or not isinstance(session_id, int):
        return None
    from arm.models.rip_session import RipSession
    return RipSession.query.get(session_id)


def hint_video_type(job, session) -> None:
    """Tell the title lookup which type to prefer, before identification.

    The matcher scores a movie result above a series result of the same
    name (and the other way round) when it has a type to go on.
    """
    if session is None or session.kind not in (KIND_MOVIE, KIND_SERIES):
        return
    if job.disctype not in VIDEO_DISCS and job.disctype not in (None, "unknown"):
        return
    job.video_type_auto = session.kind


def skips_title_lookup(job, session) -> bool:
    """True when the session rips this disc with no title lookup."""
    if session is None:
        return False
    return session.kind in (KIND_HOME_MOVIE, KIND_ISO) and session_applies(session.kind, job.disctype)


def apply_to_job(job, session, updater) -> bool:
    """Apply a session to a job whose disc type is known.

    ``updater(args, job)`` commits column changes on the job. Returns True
    when the session applied, False when the disc is not one the session
    is for, in which case the job is left to rip automatically.
    """
    if session is None:
        return False
    label = KINDS.get(session.kind, {}).get("label", session.kind)
    if not session_applies(session.kind, job.disctype):
        logging.info(
            "Session '%s' is for %s discs. This disc is %s, so it is ripped automatically.",
            session.name, label, job.disctype,
        )
        return False

    logging.info("Applying session '%s' (%s)", session.name, label)
    for key, value in config_values(session).items():
        setattr(job.config, key, value)
        logging.info("Session '%s' sets %s=%s", session.name, key, value)

    args = {}
    if session.kind == KIND_MOVIE:
        args.update({"video_type": "movie", "video_type_auto": "movie"})
    elif session.kind == KIND_SERIES:
        # Episodes are separate titles, each named from its own metadata.
        args.update({"video_type": "series", "video_type_auto": "series", "multi_title": True})
    elif session.kind == KIND_ISO:
        # The data path copies the disc to an image with dd.
        args.update({"disctype": "data"})
    updater(args, job)
    return True
