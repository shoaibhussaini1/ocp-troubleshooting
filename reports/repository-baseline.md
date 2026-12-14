# Repository baseline

**Last reviewed:** 2026-12-13

- Source: `https://github.com/krishnamanaiducloud/ocp-troubleshooting.git`
- Baseline commit: `daa47c8` (`Add comprehensive tests for alert management, safety checks, and tool behaviors`)
- Branch at inspection: `main`; implementation branch: `codex/enterprise-ocp-diagnostic-intelligence`
- Working-tree state before edits: clean.
- Baseline structure: flat `src` Python modules, `scripts`, five Markdown runbooks plus alert playbooks, pytest fixtures, `.gitlab-ci.yml`, Copilot and Devin configuration.
- Actual baseline commands: `git status --short`; `git remote -v`; `git branch --show-current`; `git log -5 --oneline`; `rg --files` and bounded source/runbook reads.
- Confirmed mismatch: baseline tracked `scripts/ocp-login.py`; README/setup/doctor/tests refer to `scripts/ocp_login.py`. Worktree adds the canonical underscore alias and correct Copilot instructions filename, retaining the hyphen script.
- Confirmed unsafe OOM guidance: baseline selected the first container memory limit and proposed a fixed 1.5x increase. Worktree uses exact OOMKilled container status and investigation guidance without an invented target.
- Confirmed warning gap: baseline default alert focus was `critical, high`; OpenShift warning alerts were omitted. Worktree includes warnings by default.
- Initial test attempts found no Windows Python and no WSL pytest. Requirements were installed in the ignored local `.venv`; the final full suite passed (117 tests in 26.13 seconds).
- No live OpenShift, middleware, CI, performance, or security validation was performed.
- Final functional result: `wsl.exe -e bash -lc 'cd /mnt/c/Mohan/my_repo/git-hub/ocp-troubleshooting && .venv/bin/python -m pytest -q'` -> 117 passed in 26.13 seconds.
