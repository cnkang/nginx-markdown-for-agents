# I0 invariant inventory. The root Makefile includes this through targets.mk.

.PHONY: stretch-invariants test-stretch-invariants

stretch-invariants:
	python3 tools/stretch/invariants.py --check

test-stretch-invariants:
	python3 -m pytest tools/stretch/tests/test_invariants.py -q --tb=short
