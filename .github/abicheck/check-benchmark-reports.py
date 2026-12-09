import hashlib
import json
import sys
from pathlib import Path

def summary(doc):
    return {
        'verdict': doc['verdict'],
        'exit': doc.get('exit'),
        'libraries': [
            {
                k: lib[k] for k in (
                    'library','verdict','findings','findings_total_count',
                    'findings_truncated','findings_truncated_kinds','change_inventory',
                ) if k in lib
            }
            for lib in doc['libraries']
        ],
        'change_inventory': doc.get('change_inventory'),
        'dependency_changes': doc.get('dependency_changes'),
    }

root = Path(sys.argv[1])
profiles = sorted(p.name for p in (root/'before').glob('*.json'))
assert len(profiles)==2, profiles
for profile in profiles:
    before, after = [summary(json.loads((root / mode / profile).read_text()))
                     for mode in ('before','after')]
    print(profile, 'verdict', before['verdict'], after['verdict'])
    for mode, doc in (('before',before), ('after',after)):
        print(mode, [(m['library'],m['verdict'],m.get('findings_total_count'),len(m.get('findings', []))) for m in doc['libraries']])
        print('sha256', hashlib.sha256(json.dumps(doc,sort_keys=True).encode()).hexdigest())
    assert len(before['libraries']) == len(after['libraries']) == 6
    if before != after:
        for lhs,rhs in zip(before['libraries'],after['libraries'],strict=True):
            for k in lhs.keys()|rhs.keys():
                if lhs.get(k)!=rhs.get(k):
                    print('difference',lhs['library'],k)
                    if k=='findings':
                        for o,n in zip(lhs.get(k,[]),rhs.get(k,[])):
                            if o!=n:
                                print('first findings difference', str(o)[:900],str(n)[:900])
                                break
            print('top-level differences',[k for k in before if before[k]!=after[k]])
        raise AssertionError(f'{profile}: persisted ABI results differ')
