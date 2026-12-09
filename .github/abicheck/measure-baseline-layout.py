import hashlib
import io
import json
import sys
import time
import zipfile
from pathlib import Path

import zstandard

path = Path(sys.argv[1])
compress = zstandard.ZstdCompressor(level=11)
decompress = zstandard.ZstdDecompressor()
chunks = {}
member_payloads = {}
baseline_decoded = 0
baseline_compressed = 0
section_occurrences = 0
section_decoded = 0
manifest_rows = []
started = time.perf_counter()
with zipfile.ZipFile(path) as outer:
    for item in outer.infolist():
        if not item.filename.endswith(".bundlefacts.zip"):
            continue
        inner_data = outer.read(item)
        with zipfile.ZipFile(io.BytesIO(inner_data)) as inner:
            manifest = json.loads(inner.read("manifest.json"))
            for name, digest in manifest["library_blobs"].items():
                payload = inner.read(f"blobs/{digest}.json.zst")
                with decompress.stream_reader(io.BytesIO(payload)) as stream:
                    raw = stream.read()
                baseline_decoded += len(raw)
                baseline_compressed += len(payload)
                doc = json.loads(raw)
                sections = doc.pop("sections", None)
                if sections is None:
                    member_payloads[item.filename, name] = len(payload)
                    continue
                for key, value in sections.items():
                    encoded = json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
                    section_occurrences += 1
                    section_decoded += len(encoded)
                    ref = hashlib.sha256(encoded).hexdigest()
                    if ref not in chunks:
                        chunks[ref] = (len(encoded), len(compress.compress(encoded)))
                    sections[key] = ref
                doc["sections"] = sections
                manifest_rows.append(doc)
                print(json.dumps({"profile": item.filename, "member": name,
                                  "bytes": len(raw), "compressed_bytes": len(payload),
                                  "schema": doc.get("schema_version")}), flush=True)
manifest_size = len(json.dumps(manifest_rows, separators=(",", ":")).encode())
print(json.dumps({
    "archive_bytes": path.stat().st_size,
    "blob_bytes": baseline_compressed,
    "decoded_blob_bytes": baseline_decoded,
    "section_occurrences": section_occurrences,
    "unique_sections": len(chunks),
    "decoded_section_bytes_shared": section_decoded - sum(a for a, _ in chunks.values()),
    "estimated_section_object_payload_bytes": sum(b for _, b in chunks.values()) + manifest_size + sum(member_payloads.values()),
    "flat_library_blobs": len(member_payloads),
    "seconds": time.perf_counter() - started,
}), flush=True)
