---
name: contractos-gate
description: Run the ContractOS proof gate before merging any change
---
# Proof gate skill
- MUST run `contractos gate <slug>` and show the verdict.
- MUST fix spec failures in the contract, implementation failures in code, eval failures in the harness.
- never merge on a failing gate.
