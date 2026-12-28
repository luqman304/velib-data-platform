"""One small interface over the two warehouses: DuckDB (a local file) and Snowflake.

Both load the landing files exactly once: Snowflake's COPY INTO remembers loaded files itself, and the
DuckDB side keeps the same record in `raw.load_log`.
"""

from __future__ import annotations

import os
from pathlib import Path

import pandas as pd

from . import config as C

TABLES = {
    "station_status": {
        "fetched_at": "timestamp", "station_code": "varchar", "last_reported": "bigint",
        "bikes_mech": "integer", "bikes_ebike": "integer", "docks": "integer",
        "is_installed": "integer", "is_renting": "integer", "is_returning": "integer",
    },
    "station_information": {
        "fetched_at": "timestamp", "station_code": "varchar", "capacity": "integer",
        "name": "varchar", "lat": "double", "lon": "double",
    },
    "forecasts": {
        "issued_at": "timestamp", "origin_at": "timestamp", "station_code": "varchar",
        "horizon_h": "integer", "predicted_bikes": "double", "p_no_bike": "double",
        "model_version": "varchar",
    },
    "archive_status": {
        "ts": "timestamp", "station_key": "varchar", "name": "varchar", "capacity": "integer",
        "bikes_mech": "integer", "bikes_ebike": "integer", "operative": "boolean",
        "lat": "double", "lon": "double",
    },
}
FILES = {
    "station_status": ("status", "csv.gz"), "station_information": ("info", "csv.gz"),
    "forecasts": ("forecasts", "parquet"), "archive_status": ("archive", "parquet"),
}


class DuckDB:
    name = "DuckDB"

    def __init__(self, path: Path = C.DUCKDB_PATH):
        import duckdb

        path.parent.mkdir(parents=True, exist_ok=True)
        self.con = duckdb.connect(str(path))

    def setup(self) -> None:
        self.con.execute("create schema if not exists raw")
        self.con.execute("create table if not exists raw.load_log (table_name varchar, file varchar, "
                         "row_count bigint, loaded_at timestamp default (now() at time zone 'UTC'))")
        for t, cols in TABLES.items():
            body = ", ".join(f"{c} {ty}" for c, ty in cols.items())
            self.con.execute(f"create table if not exists raw.{t} ({body}, source_file varchar, "
                             "loaded_at timestamp)")

    def load(self, table: str, landing: Path) -> int:
        folder, ext = FILES[table]
        done = {r[0] for r in self.con.execute(
            "select file from raw.load_log where table_name = ?", [table]).fetchall()}
        new = {p.relative_to(landing).as_posix(): p for p in sorted((landing / folder).glob(f"**/*.{ext}"))}
        new = {k: p for k, p in new.items() if k not in done}
        if not new:
            return 0
        cols = ", ".join(f"cast({c} as {ty}) as {c}" for c, ty in TABLES[table].items())
        reader = "read_csv(?, all_varchar = true, header = true, filename = true)" if ext == "csv.gz" \
            else "read_parquet(?, filename = true)"
        prefix = f"{landing.as_posix()}/"
        self.con.execute("begin")
        try:
            n = self.con.execute(
                f"insert into raw.{table} select {cols}, replace(filename, ?, ''), now() at time zone 'UTC' "
                f"from {reader}", [prefix, [str(p) for p in new.values()]]).fetchone()[0]
            self.con.execute(
                "insert into raw.load_log (table_name, file, row_count) "
                f"select ?, f.file, (select count(*) from raw.{table} t where t.source_file = f.file) "
                "from (select unnest(?::varchar[]) as file) f", [table, list(new)])
            self.con.execute("commit")
        except Exception:
            self.con.execute("rollback")
            raise
        return n

    def query(self, sql: str) -> pd.DataFrame:
        return self.con.execute(sql).df()

    def close(self) -> None:
        self.con.close()


class Snowflake:
    name = "Snowflake"

    def __init__(self):
        import snowflake.connector

        self.con = snowflake.connector.connect(
            account=os.environ["SNOWFLAKE_ACCOUNT"], user=os.environ["SNOWFLAKE_USER"],
            private_key_file=os.environ["SNOWFLAKE_PRIVATE_KEY_PATH"],
            role=os.environ.get("SNOWFLAKE_ROLE", "VELIB_PIPELINE"),
            warehouse=os.environ.get("SNOWFLAKE_WAREHOUSE", "VELIB_WH"),
            database=os.environ.get("SNOWFLAKE_DATABASE", "VELIB"),
            session_parameters={"TIMEZONE": "UTC", "QUERY_TAG": "velib-platform"},
        )

    def _run(self, sql: str) -> list[tuple]:
        with self.con.cursor() as cur:
            return cur.execute(sql).fetchall()

    def setup(self) -> None:
        self._run("create schema if not exists raw")
        self._run("create stage if not exists raw.landing")
        types = {"timestamp": "timestamp_ntz"}
        for t, cols in TABLES.items():
            body = ", ".join(f"{c} {types.get(ty, ty)}" for c, ty in cols.items())
            self._run(f"create table if not exists raw.{t} ({body}, source_file varchar, "
                      "loaded_at timestamp_ntz)")

    def load(self, table: str, landing: Path) -> int:
        folder, ext = FILES[table]
        staged = {r[0].split("/", 1)[1] for r in self._run(f"list @raw.landing/{folder}/")}
        for day in sorted({p.parent for p in (landing / folder).glob(f"**/*.{ext}")}):
            rel = day.relative_to(landing).as_posix()
            if all(f"{rel}/{p.name}" in staged for p in day.glob(f"*.{ext}")):
                continue
            self._run(f"put 'file://{day.as_posix()}/*.{ext}' @raw.landing/{rel}/ "
                      "auto_compress = false overwrite = false")
        cols = TABLES[table]
        if ext == "csv.gz":
            picks = ", ".join(f"${i}" for i in range(1, len(cols) + 1))
            fmt = "type = csv skip_header = 1 field_optionally_enclosed_by = '\"' compression = gzip"
        else:
            picks = ", ".join(f"$1:{c}::{'timestamp_ntz' if ty == 'timestamp' else ty}"
                              for c, ty in cols.items())
            fmt = "type = parquet use_logical_type = true"
        rows = self._run(
            f"copy into raw.{table} ({', '.join(cols)}, source_file, loaded_at) from (select {picks}, "
            f"metadata$filename, sysdate() from @raw.landing/{folder}/) file_format = ({fmt})")
        # With nothing new COPY returns a single one-column message instead of one row per file.
        return sum(int(r[3]) for r in rows if len(r) > 3)

    def query(self, sql: str) -> pd.DataFrame:
        with self.con.cursor() as cur:
            df = cur.execute(sql).fetch_pandas_all()
        return df.rename(columns=str.lower)

    def close(self) -> None:
        self.con.close()


def connect() -> DuckDB | Snowflake:
    if C.WAREHOUSE == "snowflake":
        return Snowflake()
    if C.WAREHOUSE == "duckdb":
        return DuckDB()
    raise ValueError(f"VELIB_WAREHOUSE must be duckdb or snowflake, not {C.WAREHOUSE!r}")
