import sys
from collections import Counter
from pathlib import Path

path = Path(sys.argv[1])
groups = ('_dump_release_member', 'dump_release_member', 'compare_release_member', 'compare_member_pair',
          'cross_source_findings', 'resolve_l5_source_graph', 'decode_graph_table', 'run_crosschecks',
          'normalize_anonymous', 'compare_members_in_processes', 'decode', 'load_bundle_facts',
          'run_client_matrix', 'compare', 'run_bounded')
inclusive = Counter()
self_time = Counter()
owner = Counter()
stages = Counter()
for line in path.read_text().splitlines():
    trace, count = line.rsplit(' ', 1)
    count = int(count)
    frames = [f.partition(' (')[0] for f in trace.split(';')]
    total_key = 'total'
    owner[total_key] += count
    if any('castxml-gcc' in f for f in trace.split(';') if f.startswith('process ')):
        owner['castxml-gcc tagged'] += count
    if any('native-clang' in f for f in trace.split(';') if f.startswith('process ')):
        owner['native-clang tagged'] += count
    stage = next((tag for tag, matcher in (
        ('member comparison', 'compare_member_pair'),
        ('snapshot graph read', 'decode_graph_table'),
        ('cross-source checks', 'run_crosschecks'),
        ('member dispatch', 'compare_release_member'),
        ('bundle read', 'load_bundle_facts'),
    ) if matcher in frames), 'other')
    stages[stage] += count
    self_time[trace.split(';')[-1]] += count
    inclusive.update({f: count for f in set(trace.split(';')) if '/abicheck/' in f or 'abicheck/' in f})
    inclusive.update({f'FUNCTION:{f}': count for f in set(frames) if any(g in f for g in groups)})
for title, values, maximum in [('owners', owner, 10), ('stages', stages, 15), ('self', self_time, 45), ('inclusive', inclusive, 90)]:
    print(title)
    for label, count in values.most_common(maximum):
        print(f'{count:7d} {count/owner["total"]:6.1%} {label}')
