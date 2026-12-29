# Roadmap

HexOS ARM works toward the official ARM's [v3 roadmap](https://github.com/automatic-ripping-machine/automatic-ripping-machine/wiki/Status-Roadmap). This page shows where each goal stands in this repo.

| Official v3 goal | Status here |
|---|---|
| Separate the UI from the ripper, then rewrite both | ✅ Done in neu. The UI is a SvelteKit app with its own FastAPI backend. The ripper runs on FastAPI. |
| pytest for all rewritten code | ✅ Done in neu, with about 2,700 Python tests and 860 frontend tests. |
| Move from docker to docker-compose, split the ripper and UI into separate containers, and network them | ✅ Done in neu (`docker-compose.yml`). |
| Move the database from SQLite to MySQL, as its own container | 🟨 Available, not the default. `docker-compose.database.yml` adds a MariaDB container, and the ripper also runs on MySQL and PostgreSQL. A new install still starts on SQLite. See [docs/database.md](docs/database.md). |
| Migrate existing users' databases to the new container | ✅ The first start against an empty database server copies the SQLite database across and leaves the file as it was. |
| Sessions: per-drive, user-editable ripping profiles (movie, TV, music formats, home movie, data, ISO) | 🟨 Partly done. TV episode matching (TVDB), transcode presets, music formats and ISO import exist. Named sessions picked per drive don't. |

## Release readiness

- ⬜ Port the official ARM changes since neu forked (2.25.0, 167 commits). See UPSTREAM.md.
- ⬜ Publish the base, ripper and UI images from this repo.
- ⬜ Move the HexOS Automatic Ripping Machine app onto the HexOS ARM images.
