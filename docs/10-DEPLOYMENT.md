# Installation and deployment

**Last reviewed:** 2026-12-13

This project runs locally as an MCP stdio server; it is not deployed into OpenShift. Existing setup is documented in `README.md` and `scripts/setup.py`. Review its actual paths before following legacy commands: the checkout currently has `scripts/ocp-login.py` while several README/script references use `scripts/ocp_login.py`.

Each user needs `oc`, Python and their own authorized login. Production contexts must remain read-only. The canonical login entry point is `scripts/ocp_login.py`; `scripts/ocp-login.py` remains for compatibility. No kubeconfig, credential, or internal host value belongs in committed examples. Setup dry-run and MCP stdio fixture startup passed; fresh-clone installation against a real client environment has not been verified.
