"""Unit tests for schedule evaluation, overrides, and external sensor compensation."""

from datetime import datetime, timedelta, timezone
import importlib.util
from pathlib import Path
import sys
import types
import unittest

# Allow importing const.py and schedule.py without full homeassistant package
PKG_PATH = Path(__file__).resolve().parents[1] / "custom_components" / "netatmo_scheduler"
pkg = types.ModuleType("netatmo_scheduler")
pkg.__path__ = [str(PKG_PATH)]
sys.modules["netatmo_scheduler"] = pkg

from netatmo_scheduler.const import (  # noqa: E402
    MODE_AWAY,
    MODE_DISABLED,
    MODE_OVERRIDE,
    MODE_PENDING_OVERRIDE,
    MODE_SCHEDULE,
    MODE_UNCONFIGURED,
)
from netatmo_scheduler.schedule import (  # noqa: E402
    OverrideSpec,
    ScheduleSlot,
    compute_compensated_setpoint,
    evaluate_entity_state,
)


class TestScheduleEvaluation(unittest.TestCase):
    """Test continuous wrap-around daily schedule and override state machine."""

    def setUp(self) -> None:
        self.tz = timezone(timedelta(hours=1))
        self.slots = [
            ScheduleSlot("07:00", 21.0),
            ScheduleSlot("09:00", 18.0),
            ScheduleSlot("18:00", 21.5),
            ScheduleSlot("22:00", 17.0),
        ]

    def test_wrap_around_before_first_slot(self) -> None:
        """03:30 should wrap around to yesterday's 22:00 slot (17.0°C)."""
        now = datetime(2026, 12, 5, 3, 30, tzinfo=self.tz)
        res = evaluate_entity_state(self.slots, None, True, now)
        self.assertEqual(res.mode, MODE_SCHEDULE)
        self.assertEqual(res.target_temperature, 17.0)
        self.assertEqual(res.next_change_at, datetime(2026, 12, 5, 7, 0, tzinfo=self.tz))

    def test_exact_slot_boundary(self) -> None:
        """At 07:00, the 07:00 slot (21.0°C) is active and next change is 09:00."""
        now = datetime(2026, 12, 5, 7, 0, tzinfo=self.tz)
        res = evaluate_entity_state(self.slots, None, True, now)
        self.assertEqual(res.mode, MODE_SCHEDULE)
        self.assertEqual(res.target_temperature, 21.0)
        self.assertEqual(res.next_change_at, datetime(2026, 12, 5, 9, 0, tzinfo=self.tz))

    def test_after_last_slot_next_change_is_tomorrow(self) -> None:
        """At 23:15, 22:00 slot is active and next change is tomorrow 07:00."""
        now = datetime(2026, 12, 5, 23, 15, tzinfo=self.tz)
        res = evaluate_entity_state(self.slots, None, True, now)
        self.assertEqual(res.mode, MODE_SCHEDULE)
        self.assertEqual(res.target_temperature, 17.0)
        self.assertEqual(res.next_change_at, datetime(2026, 12, 6, 7, 0, tzinfo=self.tz))

    def test_immediate_override_active_and_expiry(self) -> None:
        """Active override overrides schedule until end_at, then expires."""
        start = datetime(2026, 12, 5, 10, 0, tzinfo=self.tz)
        end = start + timedelta(minutes=60)
        ovr = OverrideSpec(temperature=23.0, start_at=start, end_at=end)

        mid = datetime(2026, 12, 5, 10, 20, tzinfo=self.tz)
        res_active = evaluate_entity_state(self.slots, ovr, True, mid)
        self.assertEqual(res_active.mode, MODE_OVERRIDE)
        self.assertEqual(res_active.target_temperature, 23.0)
        self.assertEqual(res_active.override_remaining_seconds, 2400)
        self.assertFalse(res_active.override_expired)

        res_expired = evaluate_entity_state(self.slots, ovr, True, end)
        self.assertEqual(res_expired.mode, MODE_SCHEDULE)
        self.assertEqual(res_expired.target_temperature, 18.0)
        self.assertTrue(res_expired.override_expired)

    def test_delayed_override_pending_then_active(self) -> None:
        """Delayed override keeps schedule active until start_at, then activates."""
        now = datetime(2026, 12, 5, 10, 0, tzinfo=self.tz)
        start = now + timedelta(minutes=45)
        end = start + timedelta(minutes=15)
        ovr = OverrideSpec(temperature=22.5, start_at=start, end_at=end)

        res_pending = evaluate_entity_state(self.slots, ovr, True, now)
        self.assertEqual(res_pending.mode, MODE_PENDING_OVERRIDE)
        self.assertEqual(res_pending.target_temperature, 18.0)
        self.assertEqual(res_pending.pending_in_seconds, 45 * 60)
        self.assertEqual(res_pending.next_change_at, start)

        res_active = evaluate_entity_state(
            self.slots, ovr, True, start + timedelta(minutes=5)
        )
        self.assertEqual(res_active.mode, MODE_OVERRIDE)
        self.assertEqual(res_active.target_temperature, 22.5)
        self.assertEqual(res_active.override_remaining_seconds, 10 * 60)

    def test_away_mode_overrides_schedule_and_respects_disabled(self) -> None:
        """Away mode overrides schedule for enabled valves, leaves disabled valves off."""
        now = datetime(2026, 12, 5, 10, 0, tzinfo=self.tz)
        res_away = evaluate_entity_state(
            self.slots, None, True, now, away_enabled=True, away_temperature=13.0
        )
        self.assertEqual(res_away.mode, MODE_AWAY)
        self.assertEqual(res_away.target_temperature, 13.0)

        res_dis = evaluate_entity_state(
            self.slots, None, False, now, away_enabled=True, away_temperature=13.0
        )
        self.assertEqual(res_dis.mode, MODE_DISABLED)
        self.assertIsNone(res_dis.target_temperature)

    def test_disabled_and_unconfigured(self) -> None:
        """Disabled and unconfigured states return None target."""
        now = datetime(2026, 12, 5, 10, 0, tzinfo=self.tz)
        res_dis = evaluate_entity_state(self.slots, None, False, now)
        self.assertEqual(res_dis.mode, MODE_DISABLED)
        self.assertIsNone(res_dis.target_temperature)

        res_unc = evaluate_entity_state([], None, True, now)
        self.assertEqual(res_unc.mode, MODE_UNCONFIGURED)
        self.assertIsNone(res_unc.target_temperature)

    def test_invalid_slot_raises(self) -> None:
        """Invalid HH:MM format raises ValueError."""
        with self.assertRaises(ValueError):
            ScheduleSlot("25:00", 20.0)

    def test_external_sensor_compensation(self) -> None:
        """Compensated setpoint offsets difference between valve and room sensor."""
        # Room is 19.5, valve reads 22.0 (+2.5 offset), target is 21.0 -> 23.5
        sp = compute_compensated_setpoint(21.0, 22.0, 19.5, min_temp=7.0, max_temp=28.0)
        self.assertEqual(sp, 23.5)

        # Clamped to max_temp
        sp_max = compute_compensated_setpoint(25.0, 26.0, 18.0, min_temp=7.0, max_temp=28.0)
        self.assertEqual(sp_max, 28.0)

        # Fallback when external sensor is None
        sp_fb = compute_compensated_setpoint(21.0, 22.0, None)
        self.assertEqual(sp_fb, 21.0)


if __name__ == "__main__":
    unittest.main()
