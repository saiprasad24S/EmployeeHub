from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, time
from math import asin, cos, radians, sin, sqrt
from typing import Any

from django.utils import timezone


@dataclass(slots=True)
class AuthenticatedPrincipal:
    email: str
    role: str
    employee_id: int | None = None
    admin_id: int | None = None
    clerk_subject: str | None = None

    @property
    def is_authenticated(self) -> bool:
        return True

    @property
    def is_anonymous(self) -> bool:
        return False


def distance_meters(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    earth_radius = 6371000
    delta_lat = radians(lat2 - lat1)
    delta_lon = radians(lon2 - lon1)
    a = sin(delta_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(delta_lon / 2) ** 2
    return 2 * earth_radius * asin(sqrt(a))


def safe_json_loads(value: Any) -> Any:
    if value in (None, ""):
        return None
    if isinstance(value, (dict, list)):
        return value
    return json.loads(value)


def day_bounds(target_date: date | None = None) -> tuple[datetime, datetime]:
    """Return timezone-aware (start_of_day, end_of_day) for MySQL index-friendly range queries."""
    target = target_date or timezone.localdate()
    tz = timezone.get_current_timezone()
    return (
        timezone.make_aware(datetime.combine(target, time.min), tz),
        timezone.make_aware(datetime.combine(target, time.max), tz),
    )
