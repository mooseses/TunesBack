"""Listening Age, based on the "reminiscence bump" theory.

Find the 5-year span of release years you played most (your "formative era")
and work out how old you would be if you were 18 in the middle of it.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Mapping, Sequence

WINDOW_SIZE = 5
FORMATIVE_AGE = 18


@dataclass(frozen=True, slots=True)
class ListeningAge:
    age: int
    era_start: int
    era_end: int
    reference_year: int
    years: Mapping[int, int] = field(default_factory=dict)  # plays by release year
    plays: int = 0  # all of them, also of songs without a release year
    sources: Sequence[str] = ()  # where they're from

    @property
    def era_center(self) -> int:
        return self.era_start + WINDOW_SIZE // 2

    @property
    def era_label(self) -> str:
        """e.g. "Mid 00s" for an era centred on 2005."""
        year = self.era_center
        within = year % 10
        prefix = "Early" if within < 4 else ("Mid" if within < 7 else "Late")
        return f"{prefix} {str(year // 10 * 10)[-2:]}s"

    def to_dict(self) -> dict:
        return {"age": self.age, "era_start": self.era_start, "era_end": self.era_end, "era_label": self.era_label,
                "reference_year": self.reference_year, "plays": self.plays, "sources": list(self.sources),
                "years": [{"year": year, "plays": plays} for year, plays in sorted(self.years.items())]}


def calculate_listening_age(plays_per_year: Mapping[int, int], reference_year: int) -> ListeningAge | None:
    """`plays_per_year` maps release year to plays. Returns None without usable data."""
    valid = {y: c for y, c in plays_per_year.items() if 1900 < y <= reference_year and c > 0}
    if not valid:
        return None

    best_start, best_sum = min(valid), -1
    latest = min(max(valid), reference_year - WINDOW_SIZE + 1)  # an era ends this year at the latest
    for start in range(min(min(valid), latest), latest + 1):
        total = sum(valid.get(start + i, 0) for i in range(WINDOW_SIZE))
        if total > best_sum:
            best_start, best_sum = start, total

    center = best_start + WINDOW_SIZE // 2
    age = reference_year - (center - FORMATIVE_AGE)
    return ListeningAge(age=age, era_start=best_start, era_end=best_start + WINDOW_SIZE - 1, reference_year=reference_year,
                        years=valid, plays=sum(valid.values()))
