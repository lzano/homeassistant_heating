"""Pure-Python schedule evaluation, override state machine, and setpoint compensation."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
import re

from .const import (
    MAX_TEMP,
    MIN_TEMP,
    MODE_AWAY,
    MODE_DISABLED,
    MODE_OVERRIDE,
    MODE_PENDING_OVERRIDE,
    MODE_SCHEDULE,
    MODE_UNCONFIGURED,
    TEMP_STEP,
)

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):([0-5]\d)$")


def round_to_half(value: float) -> float:
    """Round a temperature to the nearest 0.5°C step."""
    return round(value / TEMP_STEP) * TEMP_STEP


def clamp_temp(value: float, min_temp: float = MIN_TEMP, max_temp: float = MAX_TEMP) -> float:
    """Clamp a temperature to [min_temp, max_temp] and round to 0.5°C."""
    clamped = max(min_temp, min(max_temp, float(value)))
    return round(round_to_half(clamped), 1)


@dataclass(frozen=True)
class ScheduleSlot:
    """A single daily repeating time slot."""

    time: str  # "HH:MM"
    temperature: float

    def __post_init__(self) -> None:
        match = _TIME_RE.match(self.time.strip())
        if not match:
            raise ValueError(f"Invalid time format '{self.time}'; expected HH:MM (00:00-23:59)")
        object.__setattr__(self, "time", self.time.strip())
        object.__setattr__(self, "temperature", clamp_temp(self.temperature))

    @property
    def as_time(self) -> time:
        """Return datetime.time for this slot."""
        hh, mm = self.time.split(":")
        return time(int(hh), int(mm))

    def to_dict(self) -> dict[str, object]:
        """Serialize to JSON-compatible dict."""
        return {"time": self.time, "temperature": self.temperature}

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> ScheduleSlot:
        """Deserialize from dict."""
        return cls(
            time=str(data["time"]),
            temperature=float(data["temperature"]),  # type: ignore[arg-type]
        )


@dataclass(frozen=True)
class OverrideSpec:
    """A timed temperature override (immediate or delayed)."""

    temperature: float
    start_at: datetime
    end_at: datetime

    def __post_init__(self) -> None:
        if self.end_at <= self.start_at:
            raise ValueError("Override end_at must be after start_at")
        object.__setattr__(self, "temperature", clamp_temp(self.temperature))

    def to_dict(self) -> dict[str, object]:
        """Serialize to JSON-compatible dict."""
        return {
            "temperature": self.temperature,
            "start_at": self.start_at.isoformat(),
            "end_at": self.end_at.isoformat(),
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> OverrideSpec:
        """Deserialize from dict."""
        return cls(
            temperature=float(data["temperature"]),  # type: ignore[arg-type]
            start_at=datetime.fromisoformat(str(data["start_at"])),
            end_at=datetime.fromisoformat(str(data["end_at"])),
        )


@dataclass(frozen=True)
class ExpectedState:
    """Evaluated expected state for a managed valve/thermostat at a given instant."""

    mode: str
    target_temperature: float | None
    next_change_at: datetime | None
    override_expired: bool = False
    override_remaining_seconds: int | None = None
    pending_in_seconds: int | None = None


def _next_slot_change(sorted_slots: list[ScheduleSlot], now_local: datetime) -> datetime:
    """Return the datetime of the next scheduled slot transition after now_local."""
    now_t = now_local.time().replace(second=0, microsecond=0)
    for slot in sorted_slots:
        if slot.as_time > now_t:
            return now_local.replace(
                hour=slot.as_time.hour,
                minute=slot.as_time.minute,
                second=0,
                microsecond=0,
            )
    # Wrap to first slot tomorrow
    first = sorted_slots[0].as_time
    tomorrow = (now_local + timedelta(days=1)).replace(
        hour=first.hour,
        minute=first.minute,
        second=0,
        microsecond=0,
    )
    return tomorrow


def _active_slot(sorted_slots: list[ScheduleSlot], now_local: datetime) -> ScheduleSlot:
    """Return the active slot for now_local using continuous wrap-around."""
    now_t = (now_local.hour, now_local.minute)
    active = sorted_slots[-1]  # default wrap-around from previous day's last slot
    for slot in sorted_slots:
        st = slot.as_time
        if (st.hour, st.minute) <= now_t:
            active = slot
        else:
            break
    return active


def evaluate_entity_state(
    slots: list[ScheduleSlot],
    override: OverrideSpec | None,
    enabled: bool,
    now_local: datetime,
    away_enabled: bool = False,
    away_temperature: float | None = None,
) -> ExpectedState:
    """Evaluate expected mode, target temperature, and next transition time."""
    if not enabled:
        return ExpectedState(
            mode=MODE_DISABLED,
            target_temperature=None,
            next_change_at=None,
        )

    if away_enabled and away_temperature is not None:
        return ExpectedState(
            mode=MODE_AWAY,
            target_temperature=clamp_temp(away_temperature),
            next_change_at=None,
        )

    override_expired = False
    active_override: OverrideSpec | None = None
    pending_override: OverrideSpec | None = None

    if override is not None:
        if now_local >= override.end_at:
            override_expired = True
        elif override.start_at <= now_local < override.end_at:
            active_override = override
        else:
            pending_override = override

    if active_override is not None:
        remaining = max(0, int((active_override.end_at - now_local).total_seconds()))
        return ExpectedState(
            mode=MODE_OVERRIDE,
            target_temperature=active_override.temperature,
            next_change_at=active_override.end_at,
            override_expired=override_expired,
            override_remaining_seconds=remaining,
        )

    sorted_slots = sorted(slots, key=lambda s: (s.as_time.hour, s.as_time.minute))
    if sorted_slots:
        slot = _active_slot(sorted_slots, now_local)
        sched_target: float | None = slot.temperature
        sched_next: datetime | None = _next_slot_change(sorted_slots, now_local)
    else:
        sched_target = None
        sched_next = None

    if pending_override is not None:
        pending_in = max(0, int((pending_override.start_at - now_local).total_seconds()))
        next_change = (
            min(sched_next, pending_override.start_at)
            if sched_next is not None
            else pending_override.start_at
        )
        return ExpectedState(
            mode=MODE_PENDING_OVERRIDE,
            target_temperature=sched_target,
            next_change_at=next_change,
            override_expired=override_expired,
            pending_in_seconds=pending_in,
        )

    if not sorted_slots:
        return ExpectedState(
            mode=MODE_UNCONFIGURED,
            target_temperature=None,
            next_change_at=None,
            override_expired=override_expired,
        )

    return ExpectedState(
        mode=MODE_SCHEDULE,
        target_temperature=sched_target,
        next_change_at=sched_next,
        override_expired=override_expired,
    )


def compute_compensated_setpoint(
    target_temp: float,
    valve_current_temp: float | None,
    external_temp: float | None,
    min_temp: float = MIN_TEMP,
    max_temp: float = MAX_TEMP,
) -> float:
    """Compute the setpoint to send to the valve when an external sensor is used.

    Offset compensation:
        setpoint = target_temp + (valve_current_temp - external_temp)
    Falls back to target_temp if either reading is unavailable.
    """
    if valve_current_temp is None or external_temp is None:
        return clamp_temp(target_temp, min_temp, max_temp)
    offset = valve_current_temp - external_temp
    return clamp_temp(target_temp + offset, min_temp, max_temp)
