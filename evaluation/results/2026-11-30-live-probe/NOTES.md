# Deployed API availability and streaming probe

Three sequential single-turn questions from the frozen diagnostic were sent to
`https://adhyayan-backend-a9ng.onrender.com/api/chat` on 2026-11-30. This URL
was found in the public JavaScript of the resume's linked frontend,
`https://adhyayan-deviantecho.vercel.app/`.

The live deployment's code revision and actual provider/model were not
independently verified. The local changes in this task were not deployed.
No account configuration, services or deployment settings were changed.

One attempt timed out. The two successful first-content observations were
approximately 24.56 seconds and 0.97 seconds; both exceeded 450 ms. Read
`responses.jsonl` for the individual attempts and `summary.json` for exact
values. The script used a 45-second HTTP timeout, one client, no warmup
exclusion and empty chat histories. It is unknown whether service/provider
cold starts affected the requests.

With only two completed responses, the interpolated p95 is not a stable
production estimate. These samples do not establish Gemini-specific latency,
an SLA, a long-term failure rate or the deployed app's overall quality. They
show that this probe does not support the resume's under-450 ms claim.

Both completed responses attached sources (2/2), but that tiny sample does not
support universal 100% citation coverage or faithfulness. `review.json` is an
unfilled human-review worksheet, not a completed quality evaluation.
