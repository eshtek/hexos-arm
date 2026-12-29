# Identifying discs with TheDiscDB

ARM used to work out what a disc was from its label. A label like `FALLOUT_S1_D1` was cleaned up and searched for in OMDb or TMDb, and the best-scoring result won. A wrong match was common, and nothing said which title on a TV disc was which episode.

ARM now asks [TheDiscDB](https://thediscdb.com) first. TheDiscDB is a community database of DVDs, Blu-rays and 4K discs. It knows a disc by a fingerprint of its contents, so a match is the disc itself and not a guess.

## What a match gives

- The title, the release year of the film or series, and whether it is a movie or a series. The year is the film's year, not the year the disc was pressed.
- The IMDb id.
- The season, for a TV disc whose episodes are all from one season.
- For each title on the disc: whether it is the film, an episode (with its number and name) or an extra.

After the title scan ARM uses that list:

- Each episode gets its real number and name. Discs often hold episodes out of order. Fallout season one disc one holds episodes 3, 2, 1 in that order.
- The film is marked as the main feature. The Main feature only setting then rips that title.
- A second copy of an episode, such as the commentary version, is turned off.
- A title that is the same video as an episode or the film under another playlist is turned off.

A title can be turned back on in the job's title list before the rip starts.

TVDB episode matching is skipped for a disc whose episodes TheDiscDB named. TVDB matching guesses from running times.

## A disc TheDiscDB does not know

The disc is identified from its label, with OMDb or TMDb. A network problem counts as not known and never fails a rip.

The label search follows these rules:

- Season and disc markers are taken off before the search. `FALLOUT_SEASON_ONE_DISC_1` is searched for as "fallout".
- A season marker means a series. A drive's session (Movie, TV series) or the `VIDEOTYPE` setting outranks the marker. Results of the other kind are only used when there are none of the right kind.
- The year on a Blu-ray is when the disc was made, not when the film came out. It is not sent with the search. A result newer than the disc is left out, and an older one fits as well as one from the same year.
- TMDb is searched for movies and for series every time.
- Two results that match the name equally well are settled by which is better known.

You can add your disc to TheDiscDB at [thediscdb.com/contribute](https://thediscdb.com/contribute).

## What is sent

One request per disc, to `thediscdb.com`. It carries the disc's fingerprint and nothing else. No account or key is needed.

The fingerprints are TheDiscDB's own:

- Blu-ray and 4K: the SHA-1 of the file `AACS/Unit_Key_RO.inf`.
- DVD: the MD5 of the disc's IFO files, as libdvdread computes it.
- If the first is not known, the MD5 of the sizes of the disc's stream files.

## Turning it off

Set `DISCDB_LOOKUP: false` in `arm.yaml`, or turn off Look Up Discs in TheDiscDB under Settings, Ripping, Disc Identification. A session that rips with no title lookup (Home movie, Disc image) never asks.

## Where it lives

- `arm/services/discdb.py` holds the fingerprints, the lookup and the title naming.
- `job.disc_match` stores the match as JSON.
- `test/test_discdb.py` runs against TheDiscDB's real answers for three discs, in `test/fixtures/thediscdb`.

TheDiscDB's data is MIT licensed: [github.com/TheDiscDb/data](https://github.com/TheDiscDb/data).
