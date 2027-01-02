# Completed run evidence — scoped audit accepted

This is the completed fresh-pass run calculated by frozen commit **56e052b**.
The original calculation branch remains unchanged. The evidence branch adds
independent checks and reporting qualifications, never retuned trading rules.

- 504 requested, 502 valid price histories, 2 explicit exclusions.
- 487 common-start accounts; 15 later-start accounts kept separate.
- 4,388 native-source checkpoints. Every eligible reused tape verifies its stock
  provider, original tape and pure tactical/receipt source hashes.
- The full log shows zero cached-result resumptions. Post-run stock/SPY/QQQ and
  manifest checks verify the actual files still match the recorded fresh pass.
- Independent saved-fill reconstruction verifies 2,008 account paths and
  2,905,320 daily cash/share/equity marks.
- Annual flags are corrected against the actual NYSE year, not the archive's
  final observation. **2026 is partial through November 5.** This changes flags
  only; original CSVs are retained locally, with before/after hashes here.

Grok's resume-hash issue remains a real blocker to future resumed runs. These
fresh-pass proofs do not repair that bug or claim arbitrary resumes are safe.
Grok accepted the frozen fresh-pass outcomes within the declared review scope.
See `grok-review-status.json` for the precise independent versus local checks and remaining limitations. This does not certify a predictive investment edge.

All result tables and journals cover every included stock. Four full daily
account files are included for direct review (AAPL, PLTR, COIN and RDDT).
All 502 full daily files and the interactive dashboard are retained in the local
`outputs/audited-app-replay-v1` evidence folder; no original study was overwritten.
No credentials or personal holdings are in this evidence package.

## Real-data review inputs

`review-inputs.zip` supplies exact archived provider data, checksums, prior tape
metadata and prior tapes for AAPL, PLTR, COIN and RDDT, plus SPY and QQQ. Extract
to a temporary directory and use frozen `56e052b` or the separately versioned
hardening candidate to run `--tickers AAPL,PLTR,COIN,RDDT` with those paths and a
**new** output directory. Never overwrite the completed 504-name evidence.
This enables actual cached-call/source parity review without inventing market
data or claiming a complete independent 504-name rerun.

## Completed Grok-authored full local verification

`grok-authored-full-local-verification.json` records a successful full-archive run of Grok PR81 verifier at 99b111a810593eb7eacf743f6fd563afbe525e5b. Codex operated it locally: all 502 included hashes, 2,008 account paths, 2,905,320 daily account marks and 29,760 qualified annual rows passed. The 28 focused tests passed. Grok independently regenerated four real cases and matched curves/fills; this does not claim independent regeneration of all 502 signal paths. Frozen calculation source and returns are unchanged. PLTR/COIN published action-change diagnostic counts remain qualified, not silently rewritten.

## Final review decision

Grok desktop concluded: “Within this declared scope, no material return or accounting blocker remains for the frozen fresh-run outcomes at 56e052b.” The receipt at evidence revision73f0556 was reviewed; review scope and limits are saved in `grok-review-status.json`. The evidence manifest now includes the verification receipt and every packaged file except itself. Production is unchanged.
