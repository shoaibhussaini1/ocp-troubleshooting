# node diagnostics validation

**Status:** PARTIAL
**Last reviewed:** 2026-12-13

Basic Node readiness, pressure-condition, cordon, and `oc adm top` summaries are present and fixture-tested. The node runbook describes broader required evidence but does not imply the missing host diagnostics are implemented.

## Evidence record

- Revision: upstream-based worktree on `5d227fe` (ported from fork baseline `daa47c8`); environment: WSL2 fixture suite.
- Command: `.venv/bin/python -m pytest -q`; 127 passed, including the node summary fixture.
- Result: fixture checks include worker `MemoryPressure` and node summary.
- NOT_IMPLEMENTED: CPU pressure/PSI, disk/inodes, CRI-O/kubelet deep checks, network telemetry, hardware and live node tests.
- No OpenShift node or host-level debugging was run.

## Next evidence required

Extend node scenario fixtures and run authorized cluster validation before claiming node diagnostics complete.
