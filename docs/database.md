# Database

ARM keeps its jobs, tracks, drives and settings in a database. A new install uses a SQLite file (`/home/arm/db/arm.db`). ARM can keep the same data on a database server instead: MariaDB, MySQL or PostgreSQL.

## Running ARM on MariaDB

`docker-compose.database.yml` adds a MariaDB container and points the ripper at it. Use it on top of any other compose file.

1. Set `ARM_DATABASE_PASSWORD` in `.env`. Use letters and digits only, because the password is written into a URL.
2. Start the stack with the overlay:

   ```bash
   docker compose -f docker-compose.yml -f docker-compose.database.yml up -d
   ```

MariaDB's files live in the `arm-database` volume. Set `ARM_DATABASE_PATH` to keep them in a folder on the host instead.

## Moving an existing install

Nothing has to be exported. When the ripper first starts against an empty database server, it will:

1. bring the SQLite database up to the current schema, as every start does,
2. build the tables on the server,
3. copy every row across,
4. record the schema revision.

Steps 3 and 4 happen in one transaction. If the copy fails, the server database stays empty and the next start tries again.

The SQLite file is only read. ARM doesn't change it or remove it, so it stays as the copy to go back to. Leaving the overlay out again (or unsetting `ARM_DATABASE_URL`) returns ARM to the SQLite file as it was at the time of the move.

SQLite doesn't hold text to a column's length, and a database server does. A value that is longer than its column is shortened to fit, and the ripper's log says how many values in which column. The SQLite file keeps the full text.

## Another database server

Set `ARM_DATABASE_URL` on the ripper, or `DATABASE_URL` in `arm.yaml`, to a SQLAlchemy URL:

| Server | URL |
|---|---|
| MariaDB or MySQL | `mysql+pymysql://user:password@host:3306/arm?charset=utf8mb4` |
| PostgreSQL | `postgresql+psycopg://user:password@host:5432/arm` |

The database itself has to exist and be empty. ARM builds its tables in it. ARM refuses a database that holds tables it doesn't know, or ARM tables with rows and no schema revision, and it writes nothing to either.

Back the server up with its own tools (`mariadb-dump`, `pg_dump`). ARM only makes its automatic pre-migration copy for a SQLite file.

## For contributors

The migrations before this point were written for SQLite, and several don't run on other servers. A server database is therefore built from the models at the current revision and never replays them. Migrations added from here on must run on SQLite, MariaDB, MySQL and PostgreSQL: give every `String` a length, and don't use SQLite-only SQL.

`test/test_database_backends.py` runs against each server named in `ARM_TEST_DATABASE_URLS` (URLs separated by spaces) and is skipped without it.
