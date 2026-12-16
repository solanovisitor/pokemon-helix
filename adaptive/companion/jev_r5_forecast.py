"""Explicitly unavailable training forecasts; never relabel the r4 corpus."""
from .jev_r5_policy import forecast_availability


def lookup(snapshot: dict, *, corpus=None) -> dict:
    if snapshot.get('knowledge_policy_id') != 3:
        raise ValueError('This adapter only describes training policy3 availability')
    if corpus is not None:
        raise ValueError('No policy3 engine forecast corpus is admitted')
    return forecast_availability(snapshot)
