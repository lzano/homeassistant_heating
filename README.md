# Netatmo Scheduler for Home Assistant

A custom Home Assistant integration and Lovelace card for managing Netatmo valves and thermostats with:

- **Daily repeating time-slot schedules** per valve/thermostat (continuous 24-hour wrap-around).
- **Timed overrides (immediate or delayed)** with configurable per-valve defaults (e.g., delay 45 min, heat for 15 min) and one-click cancellation.
- **External room temperature sensor support** per valve using offset-based setpoint compensation (`target + (valve_current - external_current)`) with a 0.5°C anti-spam deadband.
- **Cloud state reconciliation** on Home Assistant startup, on entity `state_changed`, and periodically (every 5 minutes) with a post-command grace window and exponential backoff retries.
- **Single-valve / single-thermostat Lovelace card** featuring prominent Current & Target hero readouts, a light-orange background tint when heating is active, optional `show_schedule: false` compact mode, and an inline 24h schedule editor.

## Installation

### Manual
1. Copy `custom_components/netatmo_scheduler` into your Home Assistant `config/custom_components/` directory.
2. Restart Home Assistant.
3. Go to **Settings → Devices & Services → Add Integration → Netatmo Scheduler** and select your Netatmo `climate.*` entities.

### HACS
Add this repository as a custom repository (Integration) in HACS, install **Netatmo Scheduler**, and restart Home Assistant.

## Lovelace Card Configuration

Both cards are automatically registered at `/netatmo_scheduler_static/netatmo-scheduler-card.js`:

1. **Netatmo Valve Card** (`custom:netatmo-scheduler-card`): Shows Current & Target temperatures (tap Target for the override pop-up), clickable Override banner (tap to confirm cancel), and 1-tap Quick Boost + defaults configuration (`⚙`).
   ```yaml
   type: custom:netatmo-scheduler-card
   entity: climate.living_room_valve
   ```
2. **Netatmo Schedule Card** (`custom:netatmo-scheduler-schedule-card`): Dedicated two-color 24h timeline (`< 14°C` blue, `≥ 14°C` orange) and daily slot editor.
   ```yaml
   type: custom:netatmo-scheduler-schedule-card
   entity: climate.living_room_valve
   ```
3. **Netatmo Away Mode Card** (`custom:netatmo-scheduler-away-card`): Global "I am away" toggle (default 13.0°C) that overrides all enabled valves, clears active/pending overrides, and greys out target controls on Valve Cards.
   ```yaml
   type: custom:netatmo-scheduler-away-card
   title: Away Mode
   ```
