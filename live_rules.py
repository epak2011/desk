"""Canonical hosted technical pipeline, shared by worker and research replay.

This module generates technical calls. Provider observation freshness, user
positions and research narrative remain separate receipt/contract concerns.
"""
import missing_history
import tactical

VERSION = "rules-2026.12-b"


def compute(stock, benchmark):
    state = missing_history.compute(stock, benchmark)
    if not state:
        return None
    return missing_history.enforce(tactical.apply_extension_execution_overlay(state) or state)
