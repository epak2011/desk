# Engine audit release evidence

- Engine: `rules-2026.12-b`; current hosted computation is `live_rules.compute`.
- 503 archived stocks; six selected dates from December 2021 through November 5, 2026.
- 2,982 stock/date comparisons; 36 unavailable observations explicitly retained.
- Zero technical-call mismatches between the shared hosted computation and replay.
- 12 action changes from legacy worker behavior; all are now insufficient-history states.
- 926 backend tests plus 18 subtests; companion frontend 386 tests, TypeScript and production build pass.
- The compressed census pins its actual launch commit `ce63831`. Subsequent cross-timezone window correction is independently tested; all archived census inputs have date-only indexes.

This is a boundary census on an archived survivor universe, not a historical
constituent portfolio, full daily-path replay, or investment-return validation.
It cannot validate historical AI narrative, provider availability or discretionary
execution. Archived return studies are not relabeled or overwritten.

The corrected nominal split-accounting module is isolated and unscheduled. Its
legacy signal engine is explicitly marked **not current-app parity**. Frozen v4
source hashes still match; earlier paper ledgers are not restated. Do not present
those legacy ledgers as corrected current-engine evidence.

Reproduce the call census with `scripts/audit_hosted_rule_parity.py --data <archived-provider-directory> --output <new-file.json>`.
No network, database, model generation, trades or email are used by that command.
