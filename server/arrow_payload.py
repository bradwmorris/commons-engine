"""Serialize only the selected text and temporary row numbers for Quail."""

import pyarrow as pa


def encode_sample(content):
    if not content or not all(isinstance(text, str) for text in content):
        raise ValueError("Expected non-null text")
    table = pa.table({"id": range(1, len(content) + 1), "content": content})
    stream = pa.BufferOutputStream()
    with pa.ipc.new_stream(stream, table.schema) as writer:
        writer.write_table(table)
    return stream.getvalue().to_pybytes()
