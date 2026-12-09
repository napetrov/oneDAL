import json
import sys
from collections import defaultdict

open_phases = {}
totals = defaultdict(float)
members = defaultdict(dict)
with open(sys.argv[1]) as stream:
    for line in stream:
        row = json.loads(line)
        event = row['event']
        stem, _, mark = event.rpartition(':')
        attrs = row.get('attrs', {})
        pid = row['pid']
        thread_key = pid, row['thread_id']
        phase_key = thread_key, stem, attrs.get('key', '')
        now = row['t']
        if mark == 'enter':
            open_phases[phase_key] = now
        elif mark == 'exit' and phase_key in open_phases:
            totals[pid, stem] += now - open_phases.pop(phase_key)
        if event.startswith('release.member'):
            members[pid, str(attrs.get('key', ''))][event] = now
for (pid, key), events in sorted(members.items()):
    if key and (start := events.get('release.member:enter')) is not None:
        print('member', pid, key, {name: round(t - start, 2) for name, t in events.items() if t >= start})
for (pid, event), value in sorted(totals.items(), key=lambda item: -item[1])[:75]:
    print('phase', pid, event, round(value, 2))
