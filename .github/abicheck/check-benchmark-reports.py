import hashlib
import json
import sys
from pathlib import Path

def normalized(value):
    if isinstance(value, dict):
        return {
            k: normalized(v) for k, v in value.items()
            if k not in {
                'created_at', 'elapsed_seconds', 'started_at', 'completed_at',
                'duration_seconds', 'log', 'performance', 'profile_timing',
                'cache_telemetry', 'cache', 'source_path',
            }
        }
    if isinstance(value, list):
        return [normalized(v) for v in value]
    return value

root = Path(sys.argv[1])
for path in sorted((root / 'before').glob('*.json')):
    docs = [json.loads((root / mode / path.name).read_text()) for mode in ('before', 'after')]
    for i, doc in enumerate(docs):
        print(path.name, ['before','after'][i], doc.get('verdict'), sorted(doc))
        for lib in doc.get('libraries', []):
            print(' ',lib.get('library'),lib.get('verdict'),len(lib.get('changes', [])))
    def outcomes(doc):
        return [
            (lib.get('library'), lib.get('verdict'), normalized(lib.get('changes', [])))
            for lib in doc.get('libraries', [])
        ]
    outputs = list(map(outcomes,docs))
    print(path.name, 'library verdicts and findings identical:', outputs[0] == outputs[1])
    for out in outputs:
        print('  sha256', hashlib.sha256(json.dumps(out,sort_keys=True).encode()).hexdigest())
    assert outputs[0] and outputs[0] == outputs[1]
