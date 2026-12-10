# P2 registry lint. The root Makefile includes this through targets.mk.

.PHONY: stretch-registry-lint test-stretch-registry-lint

stretch-registry-lint:
	python3 tools/stretch/registry_lint.py --check

test-stretch-registry-lint:
	python3 -m pytest tools/stretch/tests/test_registry_lint.py -q --tb=short
