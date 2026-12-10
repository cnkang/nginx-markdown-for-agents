# D0 dead-code census. The root Makefile includes this through targets.mk.

.PHONY: stretch-dead test-stretch-dead

stretch-dead:
	python3 tools/stretch/dead_code.py --check

test-stretch-dead:
	python3 -m pytest tools/stretch/tests/test_dead_code.py -q --tb=short
