"""Rebuild comparison metrics and flat job measurements without API requests."""
import csv
import json
from pathlib import Path

OUT = Path(__file__).resolve().parent
rows = json.loads((OUT / 'results.json').read_text())
baseline = {j['job_id']: j['rank'] for j in rows[0]['jobs']}
comparisons = []
with (OUT / 'jobs.csv').open('w', newline='') as f:
    writer = csv.DictWriter(f, fieldnames=['test', 'rank', 'job_id', 'title', 'company', 'taxonomy'], lineterminator='\n')
    writer.writeheader()
    for row in rows:
        jobs = {j['job_id']: j['rank'] for j in row['jobs']}
        shared = baseline.keys() & jobs.keys()
        comparisons.append({
            'test': row['test'], 'http_status': row['http_status'], 'accepted': row['accepted'],
            'returned_count': row['returned_count'], 'overlap_baseline_pct': row['overlap_baseline_pct'],
            'shared_baseline_ids': len(shared) if row['accepted'] else None,
            'same_rank_as_baseline': sum(baseline[k] == jobs[k] for k in shared) if row['accepted'] else None,
            'mean_absolute_rank_shift_shared': sum(abs(baseline[k] - jobs[k]) for k in shared) / len(shared) if shared else None,
        })
        for job in row['jobs']:
            writer.writerow({'test': row['test'], **job, 'taxonomy': json.dumps(job['taxonomy'])})
(OUT / 'comparisons.json').write_text(json.dumps(comparisons, indent=2) + '\n')
print('Saved comparisons.json and jobs.csv; no API calls made.')
