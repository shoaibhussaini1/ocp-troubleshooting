# kafka validation

**Status:** NOT_RUN
**Last reviewed:** 2026-12-13

No Kafka/AMQ Streams metrics or metadata adapter is implemented in this worktree.

## Evidence record

- Tested baseline: `5d227fe` upstream base with ported changes from fork baseline `daa47c8`; WSL2 Python 3.14.
- Domain-specific commands: NOT_RUN. The full `.venv/bin/python -m pytest -q` suite passed (117 tests), but no Kafka adapter test exists.
- Result: NOT_RUN for broker health, ISR/partition, lag, KRaft/ZooKeeper, TLS/auth, Connect tasks, and database dependency scenarios.
- Blockers: optional read-only adapter contract/fixtures and authorized Kafka environment are unavailable.
- No Kafka writes, offset resets, or connector mutations were attempted.

## Next evidence required

Implement a read-only adapter and scenario fixtures before claiming Kafka validation.
