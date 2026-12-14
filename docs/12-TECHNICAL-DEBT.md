# Technical debt

**Last reviewed:** 2026-12-13

1. Consolidate package layout and canonical script names with compatibility wrappers.
2. Introduce typed collector errors and explicit result states; do not turn forbidden/unavailable into absence.
3. Replace name-prefix matching with UID and owner-reference relationships.
4. Bound all API/log/metric collection and expose skipped checks at budget limits.
5. Add reusable policy metadata, fixtures, and contract tests before expanding scenarios.
6. Separate recommendation generation from evidence collection and require explicit evidence thresholds.

Prioritize safety/correctness ahead of coverage breadth.
