"""Shared presentation rules for the study schedule exports."""

from datetime import date, timedelta
from typing import Iterator

from app.services.templates import ISO_10993_23_IC


INTRACUTANEOUS_CODE = ISO_10993_23_IC.code
INTRACUTANEOUS_APPLICATION_ORDER = next(
    step.order for step in ISO_10993_23_IC.steps if step.is_biological_reference
)


def acclimatization_observation_days(start: date, end: date) -> Iterator[date]:
    """List planned daily checks through the day before application."""
    for offset in range((end - start).days):
        yield start + timedelta(days=offset)
