"""Sequential live search experiment. Never saves headers or raw account responses.

Run with the project's .venv/bin/python. Default runs baseline only;
--suite runs controlled comparisons and stops on failures other than HTTP 400 validation.
"""
import argparse
import copy
import json
import time
from datetime import datetime, timezone
from pathlib import Path

import httpx
from dotenv import dotenv_values

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
URL = 'https://jobright.ai/swan/recommend/search'
BASE = {
    'jobTitle': 'AI Engineer, ML Engineer, Software Engineer, Data Scientist, Agentic AI Engineer',
    'jobTaxonomyList': [{'taxonomyId': '00-00-00', 'title': t} for t in
                        ['AI Engineer', 'ML Engineer', 'Software Engineer', 'Agentic AI Engineer', 'Data Scientist']],
    'country': 'US', 'workModel': [1, 2, 3], 'jobTypes': [1], 'seniority': [2],
    'daysAgo': 1, 'annualSalaryMinimum': 60000,
    'excludeSecurityClearance': True, 'excludeUsCitizen': True,
}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--suite', action='store_true')
    parser.add_argument('--followup', action='store_true')
    parser.add_argument('--valid-id', help='Only provide an ID verified from Jobright')
    parser.add_argument('--resume', action='store_true', help='Keep completed results and skip their labels')
    args = parser.parse_args()
    cookie = dotenv_values(ROOT / '.env').get('JOBRIGHT_COOKIE', '') or ''
    if cookie.lower().startswith('cookie:'):
        cookie = cookie.split(':', 1)[1].strip()
    if not cookie or '\n' in cookie or '\r' in cookie:
        print('Missing or malformed JOBRIGHT_COOKIE; no request sent.')
        return
    if '=' not in cookie:
        cookie = 'SESSION_ID=' + cookie
    secrets = [cookie] + [part.split('=', 1)[1].strip() for part in cookie.split(';') if '=' in part]

    def clean(value):
        if isinstance(value, dict):
            return {k: clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [clean(v) for v in value]
        if isinstance(value, str):
            for secret in secrets:
                if secret:
                    value = value.replace(secret, '[REDACTED]')
        return value

    plans = [('A', {}, True)]
    if args.suite:
        plans += [
            ('A_repeat', {}, True),
            ('B', {'jobTaxonomyList': None}, True),
            ('C', {'jobTitle': None}, True),
            ('D', {'jobTitle': '', 'jobTaxonomyList': []}, True),
            ('E', {'jobTitle': 'Software Engineer', 'jobTaxonomyList': []}, True),
            ('F', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '00-00-00', 'title': 'Software Engineer'}]}, True),
            ('G', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '00-00-00', 'title': 'Registered Nurse'}]}, True),
        ]
        if args.valid_id:
            plans.append(('H', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': args.valid_id, 'title': 'Software Engineer'}]}, True))
        plans += [('A_end', {}, True), ('A_no_refresh', {}, False), ('A_no_refresh_repeat', {}, False)]
    if args.followup:
        plans = [
            ('C_repeat', {'jobTitle': None}, True),
            ('I_conflict', {'jobTitle': 'Registered Nurse'}, True),
            ('F_repeat', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '00-00-00', 'title': 'Software Engineer'}]}, True),
            ('H_repeat', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '01-01-01', 'title': 'Software Engineer'}]}, True),
            ('J_matched_id_title', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '01-01-01', 'title': 'Backend Engineer'}]}, True),
            ('K_no_id', {'jobTitle': '', 'jobTaxonomyList': [{'title': 'Software Engineer'}]}, True),
            ('G_repeat', {'jobTitle': '', 'jobTaxonomyList': [{'taxonomyId': '00-00-00', 'title': 'Registered Nurse'}]}, True),
            ('A_final', {}, True),
        ]
    results = json.loads((OUT / 'results.json').read_text()) if args.resume else []
    completed = {r['test'] for r in results}
    with httpx.Client(timeout=30, follow_redirects=False, trust_env=False) as client:
        for label, changes, refresh in plans:
            if label in completed:
                continue
            if results:
                time.sleep(3)
            body = copy.deepcopy(BASE)
            for k, v in changes.items():
                if v is None:
                    body.pop(k, None)
                else:
                    body[k] = v
            params = {'searchType': 'job_title', 'refresh': str(refresh).lower(),
                      'count': 20, 'position': 0, 'sortCondition': 0}
            row = {'test': label, 'timestamp_utc': datetime.now(timezone.utc).isoformat(),
                   'params': params, 'body': body, 'http_status': None, 'accepted': False,
                   'returned_count': None, 'jobs': [], 'overlap_baseline_pct': None}
            try:
                response = client.post(URL, params=params, json=body,
                                       headers={'Cookie': cookie, 'Accept': 'application/json'})
                row['http_status'] = response.status_code
                try:
                    payload = response.json()
                except ValueError:
                    payload = {}
                    row['failure'] = 'Non-JSON response; raw body intentionally not saved'
                if not isinstance(payload, dict):
                    payload = {}
                row['api_success'] = payload.get('success')
                row['api_error_code'] = payload.get('errorCode')
                row['api_error_message'] = payload.get('errorMsg')
                result = payload.get('result')
                entries = result.get('jobList') if isinstance(result, dict) else None
                row['accepted'] = response.is_success and payload.get('success') is True and isinstance(entries, list)
                if row['accepted']:
                    row['returned_count'] = len(entries)
                    for rank, entry in enumerate(entries, 1):
                        job = entry.get('jobResult') or {}
                        company = entry.get('companyResult') or {}
                        row['jobs'].append({'rank': rank, 'job_id': job.get('jobId'),
                            'title': job.get('jobTitle'), 'company': company.get('companyName'),
                            'taxonomy': {k: v for k, v in job.items() if 'taxonomy' in k.lower() or 'category' in k.lower()}})
                    row['job_field_names'] = sorted({k for e in entries for k in (e.get('jobResult') or {})})
                    baseline = {j['job_id'] for j in (results[0] if results else row)['jobs'] if j['job_id']}
                    ids = {j['job_id'] for j in row['jobs'] if j['job_id']}
                    row['overlap_baseline_pct'] = 100 * len(baseline & ids) / len(baseline) if baseline else None
                else:
                    row['failure'] = row.get('failure', 'HTTP or application-level rejection')
            except httpx.RequestError as error:
                row['failure'] = 'Transport failure: ' + type(error).__name__
            results.append(clean(row))
            (OUT / 'results.json').write_text(json.dumps(results, indent=2) + '\n')
            print(json.dumps({k: results[-1].get(k) for k in ['test', 'http_status', 'accepted', 'returned_count', 'api_error_code', 'api_error_message', 'failure']}), flush=True)
            # A normal input-validation rejection is evidence, not a rate limit.
            if not row['accepted'] and row['http_status'] != 400:
                break

if __name__ == '__main__':
    main()
