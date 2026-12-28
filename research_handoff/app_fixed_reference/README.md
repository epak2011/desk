# Archived APP_FIXED execution reference

Codex located the original local Notion attachment after Grok reported it inaccessible. These are selected source files and contract/QA documents extracted byte-for-byte from that ZIP, with SHA-256 provenance in manifest.json. No raw market histories, personal holdings, or public receipt dumps were copied.

Start with execution-interpretation-v1.md, research-code/execution.py, simulate_app50.py, annual.py, test_execution.py.reference and the wallet verification scripts. They specify priority, repeated adds, trim reset, saved targets/stops and reentry mechanics that summary notes alone did not establish.

These scripts expect the original workspace paths (work/trading-desk and associated archived tapes/provider files). They are reference evidence, not a plug-and-play runnable package. Inspect archived source identities before adapting dependencies. Adaptation to the current shared adapter requires a separately named version, an action/position transition fixture suite, and independently reconciled cash/shares. Do not claim a current run exactly reproduces the old dataset or user trades. Preserve the already-completed entry-only study and the fact that it excludes management.

The old primary cash convention used lagged yield with zero-yield sensitivity; the requested next comparable historical test uses zero cash yield as primary and reports that difference. No production behavior or new performance claim is implied by supplying the reference.

The archived test is stored with a `.reference` suffix so automated discovery does not execute an old workspace-dependent harness as a current repository test. Its bytes and archive-member provenance remain unchanged.
