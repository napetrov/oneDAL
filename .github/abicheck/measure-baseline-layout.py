import hashlib
import io
import json
import sys
import zipfile
from pathlib import Path

import zstandard

path = Path(sys.argv[1])
members = {}
with zipfile.ZipFile(path) as outer:
    for item in outer.infolist():
        if not item.filename.endswith(".bundlefacts.zip"):
            continue
        data = outer.read(item)
        with zipfile.ZipFile(io.BytesIO(data)) as inner:
            manifest = json.loads(inner.read("manifest.json"))
            entries = {}
            for name, digest in manifest["library_blobs"].items():
                with inner.open(f"blobs/{digest}.json.zst") as compressed:
                    with zstandard.ZstdDecompressor().stream_reader(compressed) as decoded:
                        raw = decoded.read()
                doc = json.loads(raw)
                sections = doc.get("sections", {})
                entries[name] = {
                    "schema": doc.get("schema_version"),
                    "decoded_bytes": len(raw),
                    "sections": {
                        key: hashlib.sha256(json.dumps(value, separators=(",", ":"), sort_keys=True).encode()).hexdigest()
                        for key, value in sections.items()
                    },
                }
            members[item.filename] = {"archive_bytes": len(data), "members": entries}
print(json.dumps({"archive_bytes": path.stat().st_size, "profiles": members}, indent=2))
