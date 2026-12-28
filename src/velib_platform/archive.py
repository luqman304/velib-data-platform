"""Community archive of the feed (11 million rows, November 2020 to April 2021) into the landing zone."""

from __future__ import annotations

from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import requests

from . import config as C

COLUMNS = ["ts", "capacity", "bikes_mech", "bikes_ebike", "name", "geo", "operative"]
SCHEMA = pa.schema([
    ("ts", pa.timestamp("us")), ("station_key", pa.string()), ("name", pa.string()),
    ("capacity", pa.int32()), ("bikes_mech", pa.int32()), ("bikes_ebike", pa.int32()),
    ("operative", pa.bool_()), ("lat", pa.float64()), ("lon", pa.float64()),
])


def parse(chunk: pd.DataFrame) -> pd.DataFrame:
    """The archive has no header and no station id: the coordinates are the only key."""
    geo = chunk["geo"].str.replace(" ", "", regex=False)
    latlon = geo.str.extract(r"^(-?[\d.]+),(-?[\d.]+)$")
    out = pd.DataFrame({
        "ts": pd.to_datetime(chunk["ts"], format="%Y-%m-%dT%H:%MZ", errors="coerce"),
        "station_key": geo, "name": chunk["name"],
        **{c: pd.to_numeric(chunk[c], errors="coerce").astype("Int32")
           for c in ("capacity", "bikes_mech", "bikes_ebike")},
        "operative": chunk["operative"].map({"True": True, "False": False}),
        "lat": pd.to_numeric(latlon[0], errors="coerce"), "lon": pd.to_numeric(latlon[1], errors="coerce"),
    })
    return out[out["ts"].notna() & out["lat"].notna() & out["operative"].notna()]


def land(landing: Path = C.LANDING) -> tuple[int, int]:
    """Download, parse in chunks and write one parquet file. Returns rows kept and rows dropped."""
    out = landing / "archive" / "stations_2020_2021.parquet"
    if out.exists():
        return pq.read_metadata(out).num_rows, 0
    out.parent.mkdir(parents=True, exist_ok=True)
    zipped = out.with_suffix(".zip.tmp")
    with requests.get(C.ARCHIVE_URL, stream=True, timeout=60) as r:
        r.raise_for_status()
        with zipped.open("wb") as f:
            for part in r.iter_content(1 << 20):
                f.write(part)
    kept = read = 0
    tmp = out.with_suffix(".tmp")
    with pq.ParquetWriter(tmp, SCHEMA, compression="zstd") as w:
        for chunk in pd.read_csv(zipped, compression="zip", header=None, names=COLUMNS, dtype=str,
                                 chunksize=1_000_000, on_bad_lines="skip", keep_default_na=False):
            df = parse(chunk)
            read, kept = read + len(chunk), kept + len(df)
            w.write_table(pa.Table.from_pandas(df, schema=SCHEMA, preserve_index=False))
    tmp.replace(out)
    zipped.unlink()
    return kept, read - kept
