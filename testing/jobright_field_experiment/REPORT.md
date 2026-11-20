# Jobright live field experiment — November 20, 2026

## Result

For this account and `searchType=job_title`, keep `jobTaxonomyList` and remove `jobTitle`. Omitting `jobTitle` twice preserved all 20 baseline job IDs. A contradictory `jobTitle="Registered Nurse"` also preserved all 20. Omitting or emptying `jobTaxonomyList` failed validation. This establishes first-page membership equivalence in these trials, not permanent equivalence of all rankings or pages.

## Method and audit trail

Executed 21 successful network round trips: one pilot and 20 recorded comparisons. The pilot was at 07:19:06 UTC; comparisons ran 07:19:23–07:21:02 UTC (01:19–01:21 America/Chicago). An earlier restricted-network attempt failed locally with ConnectError; it produced no HTTP response. Network-enabled execution then succeeded. No authentication failures, rate limits, or blocking were observed.

All calls were sequential POSTs to `https://jobright.ai/swan/recommend/search`. Comparison calls were separated by at least three seconds. Fixed query parameters: `searchType=job_title`, `count=20`, `position=0`, `sortCondition=0`. `refresh=true` except for the two explicitly labeled refresh controls. All non-title filters exactly match the user's configuration: US; workModel [1,2,3]; jobTypes [1]; seniority [2]; daysAgo 1; annualSalaryMinimum 60000; excludeSecurityClearance true; excludeUsCitizen true.

B and C omit the unused field entirely. D, E, F, G, and H use explicit empty strings/lists as indicated. F/G/H differ in one taxonomy field at a time. H uses `01-01-01`, observed in actual baseline job metadata as Backend Engineer; this proves it is a real returned classification ID, not that the search endpoint supports that classification version.

The initial runner conservatively stopped after B's validation rejection. It was resumed after distinguishing ordinary HTTP 400 validation from service blocking. All measurements were retained. Subsequent HTTP 400 validations were recorded without aborting; other unsuccessful responses stop the script.

Only whitelisted job fields and API success/error metadata were saved. No response headers, raw account responses, recommendation notes, or cookies were saved. The script reads `.env` locally and redacts cookie values before saving or printing. No production code or local database was modified. Search calls can affect Jobright's session recommendation state; that is an observed aspect of the endpoint.

## Comparison table

Overlap = unique returned IDs also present in A / 20 baseline IDs × 100. Counts are jobs returned on this page, not total matching jobs. Rejected requests have N/A counts, not zero matches. Every HTTP 200 below also had API `success=true` and a job list; that establishes acceptance, not filter enforcement.

| Test | Changed title fields / control | HTTP | Returned | Overlap with A | Main observation |
|---|---|---:|---:|---:|---|
| A | Both original fields | 200 | 20 | 100% | Engineering/data results, including AI and software roles |
| A repeat | Identical A | 200 | 20 | 100% | 10 jobs changed rank; membership stable |
| B | Original jobTitle; taxonomy omitted | 400 | N/A | N/A | `errorCode=20000`, `must not be empty` |
| C | Original taxonomy; jobTitle omitted | 200 | 20 | 100% | Exact same order as immediately preceding A repeat |
| D | jobTitle=""; taxonomy=[] | 400 | N/A | N/A | Same validation rejection |
| E | jobTitle="Software Engineer"; taxonomy=[] | 400 | N/A | N/A | Title alone cannot replace taxonomy list |
| F | jobTitle=""; taxonomy 00-00-00 / Software Engineer | 200 | 20 | 40% | Software roles; 8 baseline IDs shared |
| G | F with taxonomy title Registered Nurse | 200 | 2 | 0% | Resident Care Coordinator; NICU Unit Secretary, FT |
| H | F with taxonomy ID 01-01-01 | 200 | 0 | 0% | Changing only ID eliminates returned jobs |
| A end | Identical A, after F/G/H | 200 | 20 | 100% | Baseline membership restored |
| A no refresh | A with refresh=false | 200 | 20 | 0% | Different engineering/data jobs despite position=0 |
| A no refresh repeat | Identical preceding request | 200 | 20 | 0% | Also shares zero IDs with preceding false-refresh call |
| C repeat | Original taxonomy; jobTitle omitted | 200 | 20 | 100% | Reproduces membership equivalence |
| I conflict | Original taxonomy; jobTitle="Registered Nurse" | 200 | 20 | 100% | Engineering/data results unchanged in membership |
| F repeat | Identical F | 200 | 20 | 40% | Same 20 IDs as F, with ranking changes |
| H repeat | Identical H | 200 | 0 | 0% | Reproduces zero results |
| J matched ID/title | jobTitle=""; 01-01-01 / Backend Engineer | 200 | 0 | 0% | Matching returned category label does not rescue search |
| K no ID | jobTitle=""; taxonomy title Software Engineer, ID omitted | 200 | 0 | 0% | Accepted but not equivalent to 00-00-00 |
| G repeat | Identical G | 200 | 2 | 0% | Same two healthcare jobs in the same order |
| A final | Identical A | 200 | 20 | 100% | Confirms stable baseline membership at end |

Pilot A also returned 20 jobs. Full IDs, titles, company names, category metadata, request payloads, times, and rank positions are in `pilot.json` and `results.json`. `jobs.csv` is the flat per-job table; `comparisons.json` includes shared-ID counts and rank displacement against A. `analyze.py` regenerates these two derived files without network calls.

## Answers to the six questions

1. **What does jobTitle do?** No detectable effect on the top-20 membership in this mode when the taxonomy list is present. Omission and a contradictory nurse title both preserved A's membership. It was not sufficient on its own: B and E were rejected. An effect on unobserved pages, other search modes, logging, or subtle ranking is not excluded.

2. **What does jobTaxonomyList do?** It is required at the list level in the tested request schema and drives the effective role query. Replacing the five-entry list with Software Engineer changed membership; changing its title to Registered Nurse changed the result domain. Results are not literal exact-title matches: Software Engineer includes SW Engineer, Software Developer, and Software Test Engineer I.

3. **ID, title, or both?** Both matter to observed behavior. With ID held at 00-00-00, changing the title changes results. With title held at Software Engineer, changing the ID to 01-01-01 changes 20 jobs to zero, reproduced on repeat. Omitting the ID also returns zero. This does not prove that ordinary IDs are actively matched to job categories: they might select an unsupported/legacy code path or yield no candidates under these filters.

4. **What does 00-00-00 mean?** Its exact documented meaning was not established. It is operationally a working value for title-driven entries here. Different titles under that same ID produce different results, so treating it as an unconditional 'match everything' wildcard is unsupported. A custom/free-text sentinel is a plausible hypothesis, not a confirmed definition. Returned metadata exposes multiple taxonomy representations (`jobTaxonomyList`, `jobTaxonomyV3`, `firstTaxonomy`), making a version mismatch a possible explanation for H/J, but this was not proven.

5. **Are both fields necessary?** No, for the measured first page. Retain the original taxonomy entries, including their 00-00-00 IDs, and omit jobTitle. Both C trials reproduced A's membership. Exact rank invariance cannot be guaranteed because identical baseline calls themselves reordered results.

6. **AND, OR, or something else?** Observations support taxonomy precedence / an inactive jobTitle field in this mode. The contradictory title did not enforce an AND restriction. There is no positive evidence for an OR contribution from jobTitle; however, top-20 truncation cannot rule out additional lower-ranked jobs under an OR implementation. The taxonomy list appears to support multiple role alternatives, but this experiment does not establish exact Boolean logic among entries or the semantic ranking algorithm.

## Refresh and relevance

True-refresh baselines repeatedly returned the same membership while ordering varied. Two consecutive false-refresh calls each returned 20 previously unseen IDs relative to A, and were mutually disjoint, even at position 0. This is consistent with a session cursor or seen-job suppression. The exact internal mechanism is unknown. Use refresh=true for comparable fresh-search tests; do not treat repeated refresh=false calls as stable first-page controls. This does not imply changing the application's pagination strategy without a separate pagination test.

Baseline and C/I results were broadly relevant to engineering/data intent, with adjacent roles such as Associate Data Engineer, AI Data Products. F was broadly software-relevant. G's two jobs were healthcare-adjacent, not exact Registered Nurse titles, so its precision is weak if the intent is specifically an RN position. H/J/K provide no relevance evidence because they are empty. Relevance assessment uses returned titles and taxonomy categories, not a full qualification or job-description review.

## Simplest supported configuration

Remove only `jobTitle`; keep all other existing filters unchanged:

```python
FILTERS = {
    "jobTaxonomyList": [
        {"taxonomyId": "00-00-00", "title": "AI Engineer"},
        {"taxonomyId": "00-00-00", "title": "ML Engineer"},
        {"taxonomyId": "00-00-00", "title": "Software Engineer"},
        {"taxonomyId": "00-00-00", "title": "Agentic AI Engineer"},
        {"taxonomyId": "00-00-00", "title": "Data Scientist"},
    ],
    "country": "US",
    "workModel": [1, 2, 3],
    "jobTypes": [1],
    "seniority": [2],
    "daysAgo": 1,
    "annualSalaryMinimum": 60000,
    "excludeSecurityClearance": True,
    "excludeUsCitizen": True,
}
```

Why does Jobright expose both fields? This experiment establishes behavior, not the designers' intent. A legacy/display text field alongside a structured role selector is a plausible explanation. What is directly supported is that this endpoint accepts a redundant jobTitle field while requiring and responding to jobTaxonomyList. There is no experimental reason to send both for this application's tested search mode.

## Reproduction

From the project root, `.venv/bin/python testing/jobright_field_experiment/experiment.py --suite --valid-id 01-01-01` starts a new suite and replaces results.json. Preserve the current files before rerunning. Then `.venv/bin/python testing/jobright_field_experiment/experiment.py --followup --resume` appends the follow-ups. The ID is from the saved pilot, not invented. The default command without arguments runs only A. Credentials are loaded only from the local project `.env`.

Limitations: one account, one short time window, top 20 only, fixed restrictive filters, no server implementation or official taxonomy definition. The empty nonzero-ID trials cannot distinguish unsupported taxonomy versions from ordinary matching with no eligible candidates. No claim is made that all other filters were independently enforced.
