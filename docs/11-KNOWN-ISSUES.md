# Known issues

**Last reviewed:** 2026-12-13

- Current capability is narrower than the enterprise specification; most domains have no executable collector.
- The canonical underscore login script is now present alongside the legacy hyphenated entry point; long-term consolidation remains open.
- Error classifications and resource identity need an audit before production use.
- Warning severity and evidence-safe OOM/storage recommendations are corrected and covered by the passing fixture suite.
- OOM diagnosis still lacks historical metrics and full runtime/node context, so this MCP should give investigation steps only.
- The handbook PDF has not been mapped; no live OpenShift or middleware integration was run.
- Current CI configuration and fresh installation have not yet been validated.
