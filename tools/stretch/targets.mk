# Stretch checks. The root Makefile includes this file.
# Later PRs add tools/stretch/targets.d/*.mk and do not edit that include.

STRETCH_DIR := tools/stretch

.PHONY: stretch-census test-stretch-census

stretch-census:
	python3 $(STRETCH_DIR)/census.py --check
	python3 $(STRETCH_DIR)/census.py

test-stretch-census:
	python3 -m pytest $(STRETCH_DIR)/tests/test_census.py -q --tb=short

STRETCH_FRAGMENTS := $(wildcard $(STRETCH_DIR)/targets.d/*.mk)
ifneq ($(STRETCH_FRAGMENTS),)
include $(STRETCH_FRAGMENTS)
endif
