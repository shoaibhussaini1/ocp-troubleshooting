# handbook 180 coverage

**Status:** ID_EXTRACTION_VERIFIED; IMPLEMENTATION_COVERAGE_PARTIAL
**Last reviewed:** 2026-12-13

The supplied local PDF was visually checked on page 3 and text-extracted across all pages. IDs 1 through 180 were found exactly once and mapped to titles and the 11 handbook categories. Machine-readable entries are in `handbook-180-coverage.yaml`.

## Coverage classification

- 34 PARTIAL: existing code/test evidence covers some symptom or alert behavior, not the full scenario.
- 19 RUNBOOK_ONLY: a related operational procedure exists, with no automated policy coverage.
- 101 OPTIONAL_INTEGRATION: an external cloud, host, CI/CD, database, or middleware data source is needed and no adapter is implemented.
- 26 NOT_VERIFIED: no implemented coverage has been established.
- No entry claims full IMPLEMENTED coverage; formal policy IDs and live validation references are absent.
- All live validation states remain NOT_RUN. The policy engine and evidence collectors are incomplete.

## Evidence record

- Source document: `DevOps_SRE_Production_Issues_Handbook_18_myk6.pdf`.
- Extraction command: `pdftotext -layout <source.pdf> /tmp/ocp-handbook.txt`.
- Coverage generation: local extraction script verified exactly 180 unique IDs in the range 1-180.
- YAML validation: `.venv/bin/python .../validate_yaml.py` loaded the mapping and asserted exact ordered ID coverage.
- Environment: WSL2, Python 3.14, PyYAML from the project virtual environment.
- Implementation revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`).
- Limitation: mapping status is a local source review, not proof of actual end-to-end scenario detection. No live cloud, host, cluster, CI/CD, database, or middleware test ran.

## Next evidence required

Record the exact command, fixture or cluster scope, outcome, failures, and operational limitations here after validation. Do not mark the scope complete from documentation alone.
