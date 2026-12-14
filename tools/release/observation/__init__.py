"""Candidate-bound observation ledger tooling.

The ledger in ``docs/evidence/<tag>/post-publication/`` is the audit trail
that says how many UTC days a published release candidate was observed.  It
is only worth something if every counted row is bound to the candidate's
immutable commit: a scheduled run on the default branch, a second run recorded
for a date that already has one, or a hand-typed row without a run ID would
each inflate or corrupt the observation clock.

Modules:

- ``observation_contract``: field names, admission rules, and the coverage
  calculation shared by the validator and the recorder.
- ``validate_candidate_observation``: read-only ledger validation.
- ``record_observation``: append one row under the same contract.
"""
