"""Lossless columnar encoding of private VQL observations.

Arrow owns dictionaries, record batches and compression. The logical evidence
contract and source locators are unchanged. Historical records are converted
by the startup data migration, not by a second runtime reader.
"""

import base64
import json
from collections.abc import Mapping

import pyarrow as pa
import pyarrow.compute as pc
from pydantic_core import to_json

FORMAT = "arrow-ipc/1"


def pack_observations(records):
    """Factor repeated properties without rounding values or dropping fields."""
    paths = sorted(
        {(key,) for record in records for key in record}
        | {
            ("metadata", child)
            for record in records
            for child in record.get("metadata", {})
        }
    )
    arrays = []
    for path in paths:
        encoded = []
        for record in records:
            owner = record.get(path[0], {}) if len(path) == 2 else record
            key = path[-1]
            encoded.append(
                to_json({} if path == ("metadata",) else owner[key])
                if key in owner
                else None
            )
        arrays.append(pa.array(encoded, type=pa.large_binary()).dictionary_encode())
    table = pa.Table.from_arrays(arrays, names=[json.dumps(p) for p in paths])
    sink = pa.BufferOutputStream()
    with pa.ipc.new_stream(
        sink, table.schema, options=pa.ipc.IpcWriteOptions(compression="zstd")
    ) as writer:
        writer.write_table(table, max_chunksize=4096)
    return {"format": FORMAT, "data": base64.b64encode(sink.getvalue()).decode("ascii")}


def logical_proof_payload(payload):
    """Hash logical observation records, independent of the physical Arrow stream.

    A tool identity can also own a plain source snapshot. Only bundles declare
    the VQL observation encoding. Missing or corrupt bundle records must fail.
    """
    if "observations" not in payload and payload.get("protocol") != "vql/1":
        return payload
    return {**payload, "observations": observation_records(payload)}


def observation_records(bundle, *, locators=None):
    """Read the canonical logical records from the single stored format."""
    stored = bundle["observations"]
    if not isinstance(stored, Mapping) or stored.get("format") != FORMAT:
        raise ValueError("Unknown VQL observation storage format")
    reader = pa.ipc.open_stream(base64.b64decode(stored["data"], validate=True))
    paths = [json.loads(name) for name in reader.schema.names]
    wanted = (
        pa.array([to_json(path) for path in locators], type=pa.large_binary())
        if locators is not None
        else None
    )
    records = []
    for batch in reader:
        if wanted is not None:
            locator = batch.column(
                reader.schema.get_field_index(json.dumps(["locator"]))
            )
            batch = batch.filter(pc.is_in(locator, value_set=wanted))
        if batch.num_rows == 0:
            continue
        rows = [{} for _ in range(batch.num_rows)]
        for path, column in zip(paths, batch.columns, strict=True):
            # IPC batches can share a stream-wide dictionary. Decode only the
            # entries this batch references, instead of the entire dictionary
            # again for every 4K rows. Missing and explicit JSON null differ.
            indices = column.indices.to_pylist()
            keys = list(set(indices) - {None})
            encoded = column.dictionary.take(
                pa.array(keys, type=column.indices.type)
            ).to_pylist()
            values = dict(
                zip(keys, json.loads(b"[" + b",".join(encoded) + b"]"), strict=True)
            )
            for row, index in zip(rows, indices, strict=True):
                if index is not None:
                    owner = row.setdefault(path[0], {}) if len(path) == 2 else row
                    owner[path[-1]] = {} if path == ["metadata"] else values[index]
        records.extend(rows)
    return records
