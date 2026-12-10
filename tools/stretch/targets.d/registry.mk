# P0 bounded bug registry. The root Makefile includes this through targets.mk.

.PHONY: stretch-registry test-stretch-registry

stretch-registry:
	python3 tools/stretch/bug_registry.py --check

test-stretch-registry:
	python3 -m pytest tools/stretch/tests/test_bug_registry.py -q --tb=short
