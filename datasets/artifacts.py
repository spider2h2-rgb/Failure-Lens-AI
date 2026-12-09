import csv
import io
import json
from pathlib import PurePath

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from collector.schema import METRICS
from monitoring.validation import InvalidSample, validate_sample

MAX_ROWS = 50_000
MAX_COLUMNS = 80
MAX_UPLOAD = 8 * 1024 * 1024
MAX_DECODED = 64 * 1024 * 1024


class DatasetError(ValueError):
    pass


def validate_columns(columns):
    if not 0 < len(columns) <= MAX_COLUMNS or len(set(columns)) != len(columns):
        raise DatasetError("Use a table with 1–80 uniquely named columns.")
    if any(not isinstance(column, str) or not column.strip() or len(column) > 100 or not column.isprintable() for column in columns):
        raise DatasetError("Column names must be printable and 100 characters or fewer.")


def telemetry_rows(records):
    return [{
        "observed_at": row.observed_at.isoformat(),
        "device_id": str(row.device_id),
        "stream_id": str(row.stream_id),
        "sequence": row.sequence,
        "schema_version": row.schema_version,
        **{key: value for key, value in row.metrics.items() if key in METRICS},
    } for row in records]


def read_upload(upload):
    if upload.size > MAX_UPLOAD:
        raise DatasetError("Choose a file no larger than 8 MiB.")
    data = upload.read(MAX_UPLOAD + 1)
    kind = PurePath(upload.name).suffix.lower().lstrip(".")
    try:
        if kind == "csv":
            header = next(csv.reader(io.TextIOWrapper(io.BytesIO(data), encoding="utf-8-sig", newline="")))
            validate_columns(header)
            # Preserve literal tokens such as NA. Empty cells remain missing.
            frame = pd.read_csv(io.BytesIO(data), nrows=MAX_ROWS + 1, keep_default_na=False, na_values=[""])
        elif kind == "parquet":
            stream = pq.ParquetFile(io.BytesIO(data), arrow_extensions_enabled=False)
            validate_columns(stream.schema_arrow.names)
            if stream.metadata.num_rows > MAX_ROWS or sum(
                stream.metadata.row_group(index).total_byte_size for index in range(stream.num_row_groups)
            ) > MAX_DECODED:
                raise DatasetError("The decoded Parquet table exceeds workspace limits.")
            for field in stream.schema_arrow:
                dtype = field.type
                if not any(check(dtype) for check in (
                    pa.types.is_integer, pa.types.is_floating, pa.types.is_boolean, pa.types.is_string,
                    pa.types.is_large_string, pa.types.is_timestamp, pa.types.is_date, pa.types.is_null,
                )):
                    raise DatasetError("Use scalar CSV, JSON or Parquet columns.")
            frame = stream.read(use_threads=False).to_pandas()
        elif kind == "json":
            rows = json.loads(data)
            if isinstance(rows, dict) and rows.keys() == {"samples"}:
                rows = rows["samples"]
            if not isinstance(rows, list) or not 0 < len(rows) <= MAX_ROWS:
                raise DatasetError("JSON must contain a bounded array of records.")
            normalized = []
            columns = set()
            for row in rows:
                if not isinstance(row, dict):
                    raise DatasetError("Every JSON record must be an object.")
                if "metrics" in row:
                    device_id = row.get("device_id")
                    sample = validate_sample({key: value for key, value in row.items() if key != "device_id"})
                    row = {
                        "device_id": device_id,
                        "observed_at": sample["observed_at"].isoformat(),
                        "stream_id": str(sample["stream_id"]), "sequence": sample["sequence"],
                        "schema_version": sample["schema_version"],
                        **{key: value for key, value in sample["metrics"].items() if key in METRICS},
                    }
                if any(value is not None and type(value) not in (str, int, float, bool) for value in row.values()):
                    raise DatasetError("Use scalar JSON values or versioned telemetry objects.")
                columns.update(row)
                if len(columns) > MAX_COLUMNS:
                    raise DatasetError("Use at most 80 columns.")
                normalized.append(row)
            frame = pd.DataFrame(normalized)
        else:
            raise DatasetError("Choose a CSV, Parquet or JSON file.")
    except DatasetError:
        raise
    except (InvalidSample, RecursionError, OSError, StopIteration, ValueError, TypeError, OverflowError, pa.ArrowException) as exc:
        raise DatasetError("The selected file could not be parsed as a valid table.") from exc
    return data, kind, validate_frame(frame)


def validate_frame(frame):
    validate_columns(list(frame.columns))
    if not 0 < len(frame) <= MAX_ROWS:
        raise DatasetError("Use a nonempty table with at most 50,000 rows.")
    if int(frame.memory_usage(index=True, deep=True).sum()) > MAX_DECODED:
        raise DatasetError("The decoded table exceeds 64 MiB.")
    return frame


def parquet_bytes(frame):
    sink = pa.BufferOutputStream()
    try:
        table = pa.Table.from_pandas(frame.reset_index(drop=True), preserve_index=False)
        pq.write_table(table, sink, compression="zstd")
    except (pa.ArrowException, TypeError, ValueError) as exc:
        raise DatasetError("Some columns mix incompatible types. Normalize their source values before importing.") from exc
    result = sink.getvalue().to_pybytes()
    if len(result) > MAX_DECODED:
        raise DatasetError("The generated Parquet artifact exceeds 64 MiB.")
    return result


def read_parquet(data):
    return pq.read_table(io.BytesIO(bytes(data)), use_threads=False).to_pandas()


def quality_report(frame):
    return {
        "rows": int(len(frame)), "duplicate_rows": int(frame.duplicated().sum()),
        "missing_cells": int(frame.isna().sum().sum()),
        "missing_by_column": {str(column): int(count) for column, count in frame.isna().sum().items()},
    }


def csv_export(frame):
    def clean(value):
        if isinstance(value, str) and value.lstrip(" \t\r\n").startswith(("=", "+", "-", "@")):
            return "'" + value
        return value

    output = frame.copy()
    output.columns = [clean(name) for name in output.columns]
    for column in output.columns:
        if pd.api.types.is_string_dtype(output[column]) or output[column].dtype == object:
            output[column] = output[column].map(clean, na_action="ignore")
    return output.to_csv(index=False).encode("utf-8-sig")
