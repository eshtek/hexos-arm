from arm_contracts.enums import TrackStatus, SkipReason

from arm.database import db


class Track(db.Model):
    """ Holds all the individual track details for each job """
    track_id = db.Column(db.Integer, primary_key=True)
    job_id = db.Column(db.Integer, db.ForeignKey('job.job_id'))
    track_number = db.Column(db.String(4))
    length = db.Column(db.Integer)
    aspect_ratio = db.Column(db.String(20))
    fps = db.Column(db.Float)
    main_feature = db.Column(db.Boolean)
    basename = db.Column(db.String(256))
    filename = db.Column(db.String(256))
    orig_filename = db.Column(db.String(256))
    new_filename = db.Column(db.String(256))
    ripped = db.Column(db.Boolean)
    status = db.Column(
        db.Enum(TrackStatus, name="track_status_enum",
                native_enum=False, validate_strings=True,
                values_callable=lambda e: [m.value for m in e]),
        nullable=True,
    )
    error = db.Column(db.Text)
    source = db.Column(db.String(32))
    process = db.Column(db.Boolean)
    enabled = db.Column(db.Boolean, default=True)
    skip_reason = db.Column(
        db.Enum(SkipReason, name="track_skip_reason_enum",
                native_enum=False, validate_strings=True,
                values_callable=lambda e: [m.value for m in e]),
        nullable=True,
    )
    chapters = db.Column(db.Integer, default=0)
    filesize = db.Column(db.BigInteger, default=0)
    # Per-track title metadata (nullable — inherits job-level when null)
    title = db.Column(db.String(256), nullable=True)
    year = db.Column(db.String(4), nullable=True)
    imdb_id = db.Column(db.String(15), nullable=True)
    poster_url = db.Column(db.String(256), nullable=True)
    video_type = db.Column(db.String(20), nullable=True)
    # Episode metadata from TVDB matching
    episode_number = db.Column(db.String(10), nullable=True)
    episode_name = db.Column(db.String(256), nullable=True)
    # User-specified output filename (overrides pattern rendering)
    custom_filename = db.Column(db.String(512), nullable=True)

    def __init__(self, job_id, track_number, length, aspect_ratio,
                 fps, main_feature, source, basename, filename,
                 chapters=0, filesize=0):
        """Return a track object"""
        self.job_id = job_id
        self.track_number = track_number
        self.length = length
        self.aspect_ratio = aspect_ratio
        self.fps = fps
        self.main_feature = main_feature
        self.source = source
        self.basename = basename
        self.filename = filename
        self.status = TrackStatus.pending.value
        self.ripped = False
        # process=None means "not yet decided"; the serializer at
        # arm/api/v1/jobs.py:_track_to_dict treats NULL as True so the
        # disc-review widget can render fresh tracks as rippable until
        # the rip path explicitly sets True/False (process_single_tracks
        # for one title at a time, _mark_whole_disc_plan for a whole-disc
        # rip).
        # If we set False here, fresh-from-prescan tracks would render
        # as 'skip' in the review UI for the entire wait phase.
        self.process = None
        self.enabled = True
        self.chapters = chapters
        self.filesize = filesize

    def __repr__(self):
        return f'<Track {self.track_number}>'

    def __str__(self):
        """Returns a string of the object"""
        return self.__class__.__name__ + ": " + self.track_number


# A track this close to the largest one's size can still be the film.
MAIN_FEATURE_SIZE_SHARE = 0.8


def pick_main_feature(job_id):
    """Pick the track most likely to be the film on a single-title disc.

    Size rules a track out: an extra a tenth of the film's size is not the
    film, however many chapters it has. Among the tracks close to the largest
    one, the chapter count decides, because discs with decoy playlists pad
    them to the film's size but give them few chapters. Length, size and
    then the lowest track number break ties. Tracks with no size recorded
    are all kept, so the choice falls to chapters and length.
    """
    tracks = Track.query.filter_by(job_id=job_id).all()
    if not tracks:
        return None
    # TheDiscDB may have said which title is the film. A disc with two cuts
    # has two, and the rules below choose between them.
    tracks = [t for t in tracks if t.main_feature] or tracks
    largest = max(t.filesize or 0 for t in tracks)
    candidates = [t for t in tracks if (t.filesize or 0) >= largest * MAIN_FEATURE_SIZE_SHARE]

    def rank(track):
        number = str(track.track_number or "")
        return (
            -(track.chapters or 0),
            -(track.length or 0),
            -(track.filesize or 0),
            int(number) if number.isdigit() else float("inf"),
            number,
        )

    return min(candidates, key=rank)


def enable_tracks_for_main_feature(job, mainfeature: bool):
    """Turn a job's titles on or off for the main feature setting.

    With the setting on, and a disc that holds one film (a movie that is
    not marked multi-title), only the main feature stays on. In every other
    case all titles are on. Returns the main feature when one was picked.

    The caller commits.
    """
    from arm.constants import SINGLE_TRACK_VIDEO_TYPES

    one_film = (getattr(job, 'video_type', None) in SINGLE_TRACK_VIDEO_TYPES
                and not getattr(job, 'multi_title', False))
    if not (mainfeature and one_film):
        for track in job.tracks:
            track.enabled = True
        return None
    best = pick_main_feature(job.job_id)
    for track in job.tracks:
        track.enabled = best is not None and track.track_id == best.track_id
    return best
