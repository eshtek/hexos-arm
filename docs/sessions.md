# Sessions

A session is a ripping profile with a name. You set a drive to a session, and every disc that fits the session is ripped that way. A drive left on **Automatic** rips as ARM always has: by what it detects on the disc, with the global settings.

Sessions are useful when you know what a drive is for. One drive can be set to **TV series** while you work through a box set. Another can stay on **Movie, main feature only**.

## Where to find them

Open **Settings**, then **Drives**. Each drive has a **Session** picker. The list of sessions is under the drives, with **Add session**, **Edit** and **Delete**.

## The kinds of session

| Kind | Discs it applies to | What it does |
|---|---|---|
| Movie | DVD, Blu-ray, 4K Blu-ray | The disc is ripped as a movie. The title lookup prefers a movie result. |
| TV series | DVD, Blu-ray, 4K Blu-ray | The disc is ripped as a TV series. Each episode is its own title and is matched to an episode when a TVDB key is set. |
| Music | Audio CD | The CD is ripped with the session's audio format. |
| Home movie | DVD, Blu-ray, 4K Blu-ray | The disc is ripped with no title lookup. The disc's label is the title. |
| Disc image | DVD, Blu-ray, 4K Blu-ray, data disc | The whole disc is copied to one ISO file. Nothing is looked up or transcoded. |

A session only applies to a disc that fits its kind. When you put an audio CD in a drive set to a Movie session, the CD is ripped automatically, and none of the session's settings are used for it. The job's log says so.

A disc image is a plain copy of the disc. A copy-protected film is copied still encrypted.

## The settings a session can change

Each setting is optional. One you leave on **Global setting** keeps the value from the main settings.

| Setting | Kinds |
|---|---|
| Main feature only | Movie |
| Shortest and longest title to rip | Movie, TV series, Home movie |
| Rip method | Movie, TV series, Home movie |
| Skip transcoding | Movie, TV series, Home movie |
| Name the folder after the disc label | TV series |
| Group discs under one series folder | TV series |
| Audio format | Music |
| Error correction | Music |
| Wait for review before ripping, and for how long | All |

## The sessions you start with

A new install has seven sessions: Movie; Movie, main feature only; TV series; Music, FLAC; Music, MP3; Home movie; Disc image. No drive is set to any of them. You can edit or delete every one.

An existing install gets the same seven when it is upgraded. Its drives stay on Automatic.

## Good to know

- A job keeps the session its drive was set to when the disc went in. Changing the drive's session during a rip changes the next disc, not the current one.
- Deleting a session sets its drives back to Automatic. Jobs that already ran are not changed.
- Two sessions can't share a name.

## API

The ripper serves sessions under `/api/v1/sessions`:

- `GET /api/v1/sessions` lists them, with the number of drives set to each.
- `GET /api/v1/sessions/options` lists the kinds and the settings each kind accepts.
- `POST /api/v1/sessions`, `PATCH /api/v1/sessions/{id}` and `DELETE /api/v1/sessions/{id}` create, change and delete one.
- `PATCH /api/v1/drives/{id}` with `{"session_id": 3}` sets a drive to a session. `{"session_id": null}` sets it back to Automatic.
