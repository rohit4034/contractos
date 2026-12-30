# ContractOS — agent instructions
- MUST run the full test suite before any push and show results.
- MUST never print or commit secrets.
- MUST keep tenant isolation: tenant comes from auth, never request body.
- MUST attribute gate failures: spec vs implementation vs eval.
- never auto-apply learned items except deterministic verified cases.
- always version contracts; never mutate a published version.
