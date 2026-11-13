"""Orchestration.

Chains analysis → scenario → human review → editing, and persists each
job's artefacts in data/runs/<job_id>/, so that editing can be re-run
without starting from the recording again.

Synchronous functions; the asynchronous queue (S7) will wrap them.
"""
