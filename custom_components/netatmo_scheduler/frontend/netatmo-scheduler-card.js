/* Netatmo Scheduler Lovelace Cards (mobile-friendly, zero-dependency ES module) */

const DOMAIN = "netatmo_scheduler";

function tempToColor(temp) {
  return Number(temp) < 14 ? "#42a5f5" : "#ff9800";
}

function formatDuration(seconds) {
  if (seconds == null) return "";
  const mins = Math.max(0, Math.ceil(seconds / 60));
  if (mins < 60) return `${mins}m`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function timeToMinutes(hhmm) {
  const [h, m] = (hhmm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

function findStatusSensor(hass, climateEntityId) {
  if (!hass || !climateEntityId) return null;
  for (const [eid, st] of Object.entries(hass.states)) {
    if (
      eid.startsWith("sensor.") &&
      st.attributes &&
      st.attributes.target_entity_id === climateEntityId
    ) {
      return st;
    }
  }
  return null;
}

function findAnyStatusSensor(hass) {
  if (!hass) return null;
  for (const [eid, st] of Object.entries(hass.states)) {
    if (eid.startsWith("sensor.") && st.attributes && st.attributes.away_mode) {
      return st;
    }
  }
  return null;
}

const SYNC_LABELS = {
  synced: { text: "Synced", cls: "badge-ok" },
  reconciling: { text: "Reconciling", cls: "badge-warn" },
  mismatch_error: { text: "Mismatch", cls: "badge-err" },
  unavailable: { text: "Unavailable", cls: "badge-muted" },
  disabled: { text: "Disabled", cls: "badge-muted" },
  unconfigured: { text: "No Schedule", cls: "badge-muted" },
};

const MODAL_CSS = `
  .modal-backdrop {
    position: fixed;
    inset: 0;
    z-index: 9999;
    background: rgba(0, 0, 0, 0.52);
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 16px;
    box-sizing: border-box;
  }
  .modal-sheet {
    width: 100%;
    max-width: 420px;
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color, #111);
    border-radius: 20px;
    padding: 20px;
    box-shadow: 0 12px 40px rgba(0, 0, 0, 0.28);
    box-sizing: border-box;
  }
  @media (max-width: 600px) {
    .modal-backdrop {
      align-items: flex-end;
      padding: 0;
    }
    .modal-sheet {
      max-width: 100%;
      border-radius: 22px 22px 0 0;
      padding: 22px 18px calc(22px + env(safe-area-inset-bottom, 0px));
    }
  }
  .modal-title {
    font-size: 1.15rem;
    font-weight: 700;
    margin-bottom: 6px;
  }
  .modal-subtitle {
    font-size: 0.92rem;
    color: var(--secondary-text-color);
    margin-bottom: 18px;
    line-height: 1.4;
  }
  .modal-stepper {
    display: flex;
    align-items: center;
    justify-content: space-between;
    background: var(--secondary-background-color, #f2f4f7);
    border-radius: 14px;
    padding: 8px;
    margin-bottom: 16px;
  }
  .stepper-btn {
    width: 56px;
    height: 52px;
    border: none;
    border-radius: 12px;
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    font-size: 1.5rem;
    font-weight: 700;
    cursor: pointer;
    box-shadow: 0 1px 3px rgba(0,0,0,0.12);
  }
  .stepper-readout {
    font-size: 1.75rem;
    font-weight: 700;
  }
  .modal-fields {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
    margin-bottom: 20px;
  }
  .modal-field {
    display: flex;
    flex-direction: column;
    gap: 6px;
    font-size: 0.85rem;
    font-weight: 600;
    color: var(--secondary-text-color);
  }
  .modal-field input {
    width: 100%;
    min-height: 48px;
    padding: 8px 12px;
    font-size: 16px;
    font-weight: 600;
    border-radius: 12px;
    border: 1px solid var(--divider-color, #ccc);
    background: var(--card-background-color, #fff);
    color: var(--primary-text-color);
    box-sizing: border-box;
    text-align: center;
  }
  .modal-actions {
    display: grid;
    grid-template-columns: 1fr 1fr;
    gap: 12px;
  }
  .modal-btn {
    min-height: 48px;
    border: none;
    border-radius: 12px;
    font-size: 0.95rem;
    font-weight: 700;
    cursor: pointer;
    padding: 10px 14px;
  }
  .modal-btn.cancel {
    background: var(--secondary-background-color, #eceff1);
    color: var(--primary-text-color);
  }
  .modal-btn.primary {
    background: var(--primary-color, #03a9f4);
    color: var(--text-primary-color, #fff);
  }
  .modal-btn.danger {
    background: #e53935;
    color: #fff;
  }
`;

/* -------------------------------------------------------------------------- */
/* Card 1: Netatmo Valve / Thermostat Status & Override Card                  */
/* -------------------------------------------------------------------------- */

class NetatmoSchedulerCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._modal = null; // null | "override" | "confirm_cancel" | "defaults"
    this._draftTemp = 21.0;
    this._draftDuration = 60;
    this._draftDelay = 0;
  }

  static getConfigElement() {
    return document.createElement("netatmo-scheduler-card-editor");
  }

  static getStubConfig() {
    return { entity: "" };
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Please specify a climate 'entity' in the card configuration.");
    }
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    // Do not clobber active modal inputs while user is editing
    if (!this._modal) {
      this._render();
    }
  }

  getCardSize() {
    return 4;
  }

  _callService(service, data) {
    if (!this._hass) return;
    this._hass.callService(DOMAIN, service, data);
  }

  _isHeating(climateState, currentTemp, targetTemp) {
    if (!climateState) return false;
    const action = climateState.attributes?.hvac_action;
    if (action) return action === "heating";
    if (climateState.state === "heat" && currentTemp != null && targetTemp != null) {
      return Number(currentTemp) < Number(targetTemp);
    }
    return false;
  }

  _openOverrideModal(defaults) {
    this._draftTemp = Number(defaults.temperature ?? 21.0);
    this._draftDuration = Number(defaults.duration_minutes ?? 60);
    this._draftDelay = Number(defaults.delay_minutes ?? 0);
    this._modal = "override";
    this._render();
  }

  _openDefaultsModal(defaults) {
    this._draftTemp = Number(defaults.temperature ?? 21.0);
    this._draftDuration = Number(defaults.duration_minutes ?? 60);
    this._draftDelay = Number(defaults.delay_minutes ?? 0);
    this._modal = "defaults";
    this._render();
  }

  _openConfirmCancelModal() {
    this._modal = "confirm_cancel";
    this._render();
  }

  _closeModal() {
    this._modal = null;
    this._render();
  }

  _renderModal(friendlyName, mode, override, targetTemp, defaults) {
    if (!this._modal) return "";

    if (this._modal === "confirm_cancel" && override) {
      const isPending = mode === "pending_override";
      const detail = isPending
        ? `Scheduled ${override.temperature}°C starting in ${formatDuration(
            override.pending_in_seconds
          )}.`
        : `Active ${override.temperature}°C • ${formatDuration(
            override.remaining_seconds
          )} remaining.`;
      return `
        <div class="modal-backdrop" id="modal-backdrop">
          <div class="modal-sheet">
            <div class="modal-title">Cancel Override?</div>
            <div class="modal-subtitle">
              ${detail} The valve will return to its daily schedule${
        targetTemp != null ? ` (${Number(targetTemp).toFixed(1)}°C)` : ""
      }.
            </div>
            <div class="modal-actions">
              <button class="modal-btn cancel" id="modal-close">Keep</button>
              <button class="modal-btn danger" id="modal-confirm-cancel">Cancel Override</button>
            </div>
          </div>
        </div>
      `;
    }

    const isDefaults = this._modal === "defaults";
    const title = isDefaults
      ? `Default Override — ${friendlyName}`
      : `Set Override — ${friendlyName}`;
    const subtitle = isDefaults
      ? "Used for 1-tap Quick Boost and as the starting values when tapping Target."
      : "Override the daily schedule for a fixed duration, starting now or after a delay.";

    return `
      <div class="modal-backdrop" id="modal-backdrop">
        <div class="modal-sheet">
          <div class="modal-title">${title}</div>
          <div class="modal-subtitle">${subtitle}</div>
          <div class="modal-stepper">
            <button class="stepper-btn" id="modal-temp-minus">−</button>
            <div class="stepper-readout">${Number(this._draftTemp).toFixed(1)}°C</div>
            <button class="stepper-btn" id="modal-temp-plus">+</button>
          </div>
          <div class="modal-fields">
            <label class="modal-field">
              Delay (min)
              <input type="number" id="modal-delay" min="0" max="1440" value="${
                this._draftDelay
              }" />
            </label>
            <label class="modal-field">
              Duration (min)
              <input type="number" id="modal-dur" min="1" max="1440" value="${
                this._draftDuration
              }" />
            </label>
          </div>
          <div class="modal-actions">
            <button class="modal-btn cancel" id="modal-close">Cancel</button>
            <button class="modal-btn primary" id="${
              isDefaults ? "modal-save-defaults" : "modal-apply-override"
            }">${isDefaults ? "Save Defaults" : "Apply Override"}</button>
          </div>
        </div>
      </div>
    `;
  }

  _render() {
    if (!this.shadowRoot || !this._config.entity) return;

    const climateState = this._hass?.states?.[this._config.entity] || null;
    const statusSensor = findStatusSensor(this._hass, this._config.entity);
    const attrs = statusSensor?.attributes || {};

    const friendlyName =
      this._config.title ||
      climateState?.attributes?.friendly_name ||
      this._config.entity;

    const hasExt = Boolean(attrs.external_sensor_id);
    const currentTemp =
      attrs.current_temperature ??
      climateState?.attributes?.current_temperature ??
      null;
    const targetTemp =
      attrs.expected_temperature ?? climateState?.attributes?.temperature ?? null;
    const compensated = attrs.compensated_setpoint ?? null;

    const heating = this._isHeating(climateState, currentTemp, targetTemp);
    const enabled = attrs.enabled !== false;
    const syncStatus = attrs.sync_status || "unconfigured";
    const mode = statusSensor?.state || "unconfigured";
    const awayMode = attrs.away_mode || { enabled: false, temperature: 13.0 };
    const isAway = Boolean(awayMode.enabled);
    const override = attrs.override || null;
    const defaults = attrs.default_override || {
      temperature: 21.0,
      duration_minutes: 60,
      delay_minutes: 0,
    };

    const syncBadge = SYNC_LABELS[syncStatus] || SYNC_LABELS.unconfigured;

    let overrideBannerHtml = "";
    if (override && (mode === "override" || mode === "pending_override")) {
      const isPending = mode === "pending_override";
      const msg = isPending
        ? `Override scheduled: ${override.temperature}°C in ${formatDuration(
            override.pending_in_seconds
          )}`
        : `Override active: ${override.temperature}°C • ${formatDuration(
            override.remaining_seconds
          )} left`;
      overrideBannerHtml = `
        <button class="override-banner ${isPending ? "pending" : "active"}" id="override-banner-btn">
          <span>⏱ ${msg}</span>
          <span class="chevron">›</span>
        </button>
      `;
    }

    const compensatedNote =
      compensated != null &&
      targetTemp != null &&
      Math.abs(Number(compensated) - Number(targetTemp)) >= 0.1
        ? `<div class="sub-note">Valve: ${Number(compensated).toFixed(1)}°C</div>`
        : "";

    const delayText =
      Number(defaults.delay_minutes) > 0 ? ` in ${defaults.delay_minutes}m` : " now";

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card {
          padding: 16px;
          transition: background-color 0.3s ease, border-color 0.3s ease;
          ${
            heating
              ? "background-color: rgba(255, 152, 0, 0.14); border: 1px solid rgba(255, 152, 0, 0.45);"
              : ""
          }
        }
        .top-bar {
          display: flex;
          align-items: center;
          justify-content: space-between;
          flex-wrap: wrap;
          gap: 8px;
          margin-bottom: 12px;
        }
        .title {
          font-size: 1.08rem;
          font-weight: 700;
          color: var(--primary-text-color);
          min-width: 0;
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
          flex: 1 1 120px;
        }
        .controls {
          display: flex;
          align-items: center;
          gap: 6px;
          flex-shrink: 0;
        }
        .badge {
          font-size: 0.72rem;
          font-weight: 700;
          padding: 4px 9px;
          border-radius: 12px;
        }
        .badge-ok { background: rgba(76, 175, 80, 0.18); color: #2e7d32; }
        .badge-warn { background: rgba(255, 152, 0, 0.22); color: #ef6c00; }
        .badge-err { background: rgba(244, 67, 54, 0.2); color: #c62828; }
        .badge-muted { background: var(--secondary-background-color); color: var(--secondary-text-color); }
        .btn-icon {
          min-width: 38px;
          min-height: 38px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          border: none;
          border-radius: 10px;
          cursor: pointer;
          font-size: 1rem;
        }
        .btn-toggle {
          min-height: 38px;
          border: none;
          border-radius: 12px;
          padding: 0 12px;
          font-size: 0.78rem;
          font-weight: 700;
          cursor: pointer;
        }
        .btn-toggle.on { background: var(--primary-color); color: var(--text-primary-color, #fff); }
        .btn-toggle.off { background: var(--secondary-background-color); color: var(--secondary-text-color); }

        .hero-temps {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 10px;
          margin-bottom: 12px;
        }
        .temp-box {
          background: var(--card-background-color, rgba(255,255,255,0.72));
          border: 1px solid var(--divider-color, rgba(0,0,0,0.08));
          border-radius: 14px;
          padding: 12px 10px;
          text-align: center;
        }
        .temp-box.tappable {
          cursor: pointer;
          border: 1.5px solid rgba(3, 169, 244, 0.45);
          font: inherit;
          color: inherit;
        }
        .temp-box.tappable:active {
          transform: scale(0.98);
        }
        .temp-label {
          font-size: 0.72rem;
          font-weight: 700;
          letter-spacing: 0.05em;
          color: var(--secondary-text-color);
          text-transform: uppercase;
        }
        .temp-value {
          font-size: 1.9rem;
          font-weight: 700;
          line-height: 1.2;
          color: var(--primary-text-color);
          margin-top: 4px;
        }
        .ext-tag {
          font-size: 0.65rem;
          background: rgba(33, 150, 243, 0.16);
          color: #1976d2;
          padding: 1px 5px;
          border-radius: 6px;
          vertical-align: middle;
          margin-left: 3px;
        }
        .sub-note {
          font-size: 0.74rem;
          color: var(--secondary-text-color);
          margin-top: 3px;
        }

        .override-banner {
          width: 100%;
          min-height: 44px;
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 10px 14px;
          border: none;
          border-radius: 12px;
          margin-bottom: 10px;
          font-size: 0.88rem;
          font-weight: 600;
          cursor: pointer;
          text-align: left;
          box-sizing: border-box;
        }
        .override-banner.active {
          background: rgba(255, 152, 0, 0.24);
          color: var(--primary-text-color);
        }
        .override-banner.pending {
          background: rgba(33, 150, 243, 0.18);
          color: var(--primary-text-color);
        }
        .chevron {
          font-size: 1.25rem;
          line-height: 1;
          opacity: 0.7;
        }

        .boost-row {
          display: flex;
          align-items: center;
          gap: 8px;
        }
        .boost-btn {
          flex: 1;
          min-height: 44px;
          border: 1px solid var(--divider-color, rgba(0,0,0,0.1));
          border-radius: 12px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          font-size: 0.85rem;
          font-weight: 600;
          padding: 8px 12px;
          cursor: pointer;
          text-align: left;
        }
        .gear-btn {
          width: 44px;
          height: 44px;
          border: 1px solid var(--divider-color, rgba(0,0,0,0.1));
          border-radius: 12px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          font-size: 1.1rem;
          cursor: pointer;
          flex-shrink: 0;
        }
        .away-banner {
          width: 100%;
          padding: 9px 12px;
          border-radius: 12px;
          margin-bottom: 10px;
          font-size: 0.86rem;
          font-weight: 600;
          background: rgba(63, 81, 181, 0.14);
          color: var(--primary-text-color);
          box-sizing: border-box;
        }
        .greyed-out {
          opacity: 0.42;
          filter: grayscale(1);
          pointer-events: none;
        }
        ${MODAL_CSS}
      </style>

      <ha-card>
        <div class="top-bar">
          <div class="title">${friendlyName}</div>
          <div class="controls">
            <span class="badge ${syncBadge.cls}">${syncBadge.text}</span>
            <button class="btn-icon" id="reconcile-btn" title="Reconcile now">↻</button>
            <button class="btn-toggle ${enabled ? "on" : "off"}" id="toggle-enabled">
              ${enabled ? "ON" : "OFF"}
            </button>
          </div>
        </div>

        <div class="hero-temps">
          <div class="temp-box">
            <div class="temp-label">Current ${
              hasExt ? `<span class="ext-tag">Ext</span>` : ""
            }</div>
            <div class="temp-value">${
              currentTemp != null ? `${Number(currentTemp).toFixed(1)}°C` : "--"
            }</div>
          </div>
          <button class="temp-box tappable ${isAway ? "greyed-out" : ""}" id="target-tap" ${
      isAway ? "disabled" : ""
    } title="Tap to set override">
            <div class="temp-label">Target ✎</div>
            <div class="temp-value">${
              targetTemp != null ? `${Number(targetTemp).toFixed(1)}°C` : "--"
            }</div>
            ${compensatedNote}
          </button>
        </div>

        ${
          isAway
            ? `<div class="away-banner">🛡 Away Mode active (${Number(
                awayMode.temperature
              ).toFixed(1)}°C)</div>`
            : overrideBannerHtml
        }

        <div class="boost-row ${isAway ? "greyed-out" : ""}">
          <button class="boost-btn" id="quick-boost" ${isAway ? "disabled" : ""}>
            ⚡ Quick Boost: ${Number(defaults.temperature).toFixed(1)}°C • ${
      defaults.duration_minutes
    }m (${delayText.trim()})
          </button>
          <button class="gear-btn" id="open-defaults" ${
            isAway ? "disabled" : ""
          } title="Configure default override">⚙</button>
        </div>
      </ha-card>

      ${this._renderModal(friendlyName, mode, override, targetTemp, defaults)}
    `;

    this._bindEvents(enabled, defaults);
  }

  _bindEvents(enabled, defaults) {
    const root = this.shadowRoot;
    root.getElementById("reconcile-btn")?.addEventListener("click", () => {
      this._callService("reconcile_now", { entity_id: this._config.entity });
    });

    root.getElementById("toggle-enabled")?.addEventListener("click", () => {
      this._callService("set_enabled", {
        entity_id: this._config.entity,
        enabled: !enabled,
      });
    });

    root.getElementById("target-tap")?.addEventListener("click", () => {
      this._openOverrideModal(defaults);
    });

    root.getElementById("override-banner-btn")?.addEventListener("click", () => {
      this._openConfirmCancelModal();
    });

    root.getElementById("quick-boost")?.addEventListener("click", () => {
      this._callService("set_override", { entity_id: this._config.entity });
    });

    root.getElementById("open-defaults")?.addEventListener("click", () => {
      this._openDefaultsModal(defaults);
    });

    // Modal events
    root.getElementById("modal-backdrop")?.addEventListener("click", (e) => {
      if (e.target.id === "modal-backdrop") this._closeModal();
    });
    root.getElementById("modal-close")?.addEventListener("click", () => {
      this._closeModal();
    });
    root.getElementById("modal-confirm-cancel")?.addEventListener("click", () => {
      this._callService("cancel_override", { entity_id: this._config.entity });
      this._closeModal();
    });
    root.getElementById("modal-temp-minus")?.addEventListener("click", () => {
      this._draftTemp = Math.max(5, Math.round((this._draftTemp - 0.5) * 10) / 10);
      this._render();
    });
    root.getElementById("modal-temp-plus")?.addEventListener("click", () => {
      this._draftTemp = Math.min(30, Math.round((this._draftTemp + 0.5) * 10) / 10);
      this._render();
    });
    root.getElementById("modal-delay")?.addEventListener("change", (e) => {
      this._draftDelay = Math.max(0, Number(e.target.value) || 0);
    });
    root.getElementById("modal-dur")?.addEventListener("change", (e) => {
      this._draftDuration = Math.max(1, Number(e.target.value) || 15);
    });
    root.getElementById("modal-apply-override")?.addEventListener("click", () => {
      const delay = Math.max(0, Number(root.getElementById("modal-delay")?.value) || 0);
      const dur = Math.max(1, Number(root.getElementById("modal-dur")?.value) || 15);
      this._callService("set_override", {
        entity_id: this._config.entity,
        temperature: this._draftTemp,
        duration_minutes: dur,
        delay_minutes: delay,
      });
      this._closeModal();
    });
    root.getElementById("modal-save-defaults")?.addEventListener("click", () => {
      const delay = Math.max(0, Number(root.getElementById("modal-delay")?.value) || 0);
      const dur = Math.max(1, Number(root.getElementById("modal-dur")?.value) || 15);
      this._callService("set_valve_defaults", {
        entity_id: this._config.entity,
        default_override_temp: this._draftTemp,
        default_override_duration: dur,
        default_override_delay: delay,
      });
      this._closeModal();
    });
  }
}

/* -------------------------------------------------------------------------- */
/* Card 2: Dedicated Daily Schedule Card (Two-Color: <14°C Blue, >=14°C Orange) */
/* -------------------------------------------------------------------------- */

class NetatmoSchedulerScheduleCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._draftSlots = null;
    this._dirty = false;
    this._lastEntity = null;
  }

  static getConfigElement() {
    return document.createElement("netatmo-scheduler-card-editor");
  }

  static getStubConfig() {
    return { entity: "" };
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Please specify a climate 'entity' in the card configuration.");
    }
    this._config = { ...config };
    if (this._lastEntity !== config.entity) {
      this._draftSlots = null;
      this._dirty = false;
      this._lastEntity = config.entity;
    }
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    if (!this._dirty) {
      this._render();
    }
  }

  getCardSize() {
    return 5;
  }

  _buildTimelineSegments(slots) {
    if (!slots || slots.length === 0) return [];
    const sorted = [...slots].sort(
      (a, b) => timeToMinutes(a.time) - timeToMinutes(b.time)
    );
    const segments = [];
    const firstMin = timeToMinutes(sorted[0].time);
    if (firstMin > 0) {
      segments.push({
        start: 0,
        end: firstMin,
        temp: sorted[sorted.length - 1].temperature,
      });
    }
    for (let i = 0; i < sorted.length; i++) {
      const start = timeToMinutes(sorted[i].time);
      const end =
        i + 1 < sorted.length ? timeToMinutes(sorted[i + 1].time) : 1440;
      if (end > start) {
        segments.push({ start, end, temp: sorted[i].temperature });
      }
    }
    return segments;
  }

  _render() {
    if (!this.shadowRoot || !this._config.entity) return;

    const climateState = this._hass?.states?.[this._config.entity] || null;
    const statusSensor = findStatusSensor(this._hass, this._config.entity);
    const attrs = statusSensor?.attributes || {};

    const friendlyName =
      this._config.title ||
      climateState?.attributes?.friendly_name ||
      this._config.entity;

    const liveSlots = attrs.slots || [];
    if (this._draftSlots === null || !this._dirty) {
      this._draftSlots = liveSlots.map((s) => ({ ...s }));
    }

    const now = new Date();
    const nowPct = ((now.getHours() * 60 + now.getMinutes()) / 1440) * 100;
    const segments = this._buildTimelineSegments(this._draftSlots);

    const barHtml =
      segments.length > 0
        ? segments
            .map((seg) => {
              const width = ((seg.end - seg.start) / 1440) * 100;
              return `<div class="seg" style="width:${width}%;background:${tempToColor(
                seg.temp
              )}" title="${seg.temp}°C">${
                width > 9 ? `${seg.temp}°` : ""
              }</div>`;
            })
            .join("")
        : `<div class="seg-empty">No daily slots configured</div>`;

    const rowsHtml = this._draftSlots
      .map(
        (slot, idx) => `
        <div class="slot-row">
          <input type="time" class="slot-time" data-idx="${idx}" value="${slot.time}" />
          <span class="arrow">→</span>
          <input type="number" class="slot-temp" data-idx="${idx}" value="${slot.temperature}" min="5" max="30" step="0.5" />
          <span class="unit">°C</span>
          <button class="slot-del" data-idx="${idx}" title="Remove slot">✕</button>
        </div>`
      )
      .join("");

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card { padding: 16px; }
        .header {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 8px;
          margin-bottom: 12px;
        }
        .title {
          font-size: 1.05rem;
          font-weight: 700;
          color: var(--primary-text-color);
        }
        .legend {
          display: flex;
          gap: 8px;
          font-size: 0.72rem;
          color: var(--secondary-text-color);
        }
        .dot {
          display: inline-block;
          width: 8px;
          height: 8px;
          border-radius: 50%;
          margin-right: 3px;
        }
        .timeline-wrap {
          position: relative;
          margin-bottom: 12px;
        }
        .timeline-bar {
          display: flex;
          height: 26px;
          border-radius: 10px;
          overflow: hidden;
          background: var(--secondary-background-color);
        }
        .seg {
          display: flex;
          align-items: center;
          justify-content: center;
          font-size: 0.72rem;
          font-weight: 700;
          color: #111;
          border-right: 1px solid rgba(255,255,255,0.45);
        }
        .seg-empty {
          width: 100%;
          text-align: center;
          font-size: 0.8rem;
          line-height: 26px;
          color: var(--secondary-text-color);
        }
        .now-marker {
          position: relative;
          width: 0;
          font-size: 0.75rem;
          line-height: 1;
          color: var(--primary-text-color);
          transform: translateX(-50%);
        }
        .timeline-ticks {
          display: flex;
          justify-content: space-between;
          font-size: 0.7rem;
          color: var(--secondary-text-color);
        }

        .slot-list {
          display: flex;
          flex-direction: column;
          gap: 8px;
          margin-bottom: 12px;
        }
        .slot-row {
          display: flex;
          align-items: center;
          gap: 8px;
        }
        .slot-row input[type="time"],
        .slot-row input[type="number"] {
          min-height: 44px;
          font-size: 16px;
          font-weight: 600;
          padding: 4px 8px;
          border-radius: 10px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color);
          color: var(--primary-text-color);
          box-sizing: border-box;
        }
        .slot-row input[type="time"] { flex: 1; min-width: 105px; }
        .slot-row input[type="number"] { width: 76px; text-align: center; }
        .slot-del {
          min-width: 44px;
          min-height: 44px;
          border: none;
          border-radius: 10px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          font-size: 1rem;
          cursor: pointer;
        }
        .actions {
          display: grid;
          grid-template-columns: 1fr 1fr;
          gap: 10px;
        }
        .btn-secondary, .btn-primary {
          min-height: 44px;
          border: none;
          border-radius: 12px;
          font-size: 0.9rem;
          font-weight: 700;
          cursor: pointer;
        }
        .btn-secondary {
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
        }
        .btn-primary {
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
        }
        .muted {
          font-size: 0.85rem;
          color: var(--secondary-text-color);
        }
      </style>

      <ha-card>
        <div class="header">
          <div class="title">${friendlyName} — Schedule</div>
          <div class="legend">
            <span><i class="dot" style="background:#42a5f5"></i>&lt;14°C</span>
            <span><i class="dot" style="background:#ff9800"></i>≥14°C</span>
          </div>
        </div>

        <div class="timeline-wrap">
          <div class="timeline-bar">${barHtml}</div>
          <div class="now-marker" style="left:${nowPct}%" title="Now">▲</div>
          <div class="timeline-ticks">
            <span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span>
          </div>
        </div>

        <div class="slot-list">
          ${rowsHtml || `<div class="muted">No slots yet. Tap "+ Add Slot" to create one.</div>`}
        </div>

        <div class="actions">
          <button class="btn-secondary" id="add-slot">+ Add Slot</button>
          <button class="btn-primary" id="save-schedule">Save Schedule</button>
        </div>
      </ha-card>
    `;

    this._bindEvents();
  }

  _bindEvents() {
    const root = this.shadowRoot;
    root.querySelectorAll(".slot-time").forEach((el) => {
      el.addEventListener("change", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots[idx].time = e.target.value;
        this._dirty = true;
        this._render();
      });
    });

    root.querySelectorAll(".slot-temp").forEach((el) => {
      el.addEventListener("change", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots[idx].temperature = Number(e.target.value);
        this._dirty = true;
        this._render();
      });
    });

    root.querySelectorAll(".slot-del").forEach((el) => {
      el.addEventListener("click", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots.splice(idx, 1);
        this._dirty = true;
        this._render();
      });
    });

    root.getElementById("add-slot")?.addEventListener("click", () => {
      this._draftSlots.push({ time: "12:00", temperature: 20.0 });
      this._dirty = true;
      this._render();
    });

    root.getElementById("save-schedule")?.addEventListener("click", () => {
      if (!this._hass) return;
      this._hass.callService(DOMAIN, "set_schedule", {
        entity_id: this._config.entity,
        slots: this._draftSlots,
      });
      this._dirty = false;
      this._render();
    });
  }
}

/* -------------------------------------------------------------------------- */
/* Visual Config Editor (shared by both cards)                                */
/* -------------------------------------------------------------------------- */

class NetatmoSchedulerCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  _emitChange(newConfig) {
    this._config = newConfig;
    this.dispatchEvent(
      new CustomEvent("config-changed", {
        detail: { config: newConfig },
        bubbles: true,
        composed: true,
      })
    );
  }

  _render() {
    if (!this.shadowRoot) return;
    const climateEntities = this._hass
      ? Object.keys(this._hass.states)
          .filter((eid) => eid.startsWith("climate."))
          .sort()
      : [];

    const optionsHtml = climateEntities
      .map(
        (eid) =>
          `<option value="${eid}" ${
            this._config.entity === eid ? "selected" : ""
          }>${this._hass.states[eid].attributes?.friendly_name || eid} (${eid})</option>`
      )
      .join("");

    this.shadowRoot.innerHTML = `
      <style>
        .form { display: flex; flex-direction: column; gap: 12px; padding: 8px 0; }
        label { display: flex; flex-direction: column; gap: 6px; font-size: 0.9rem; }
        select, input[type="text"] {
          min-height: 44px;
          font-size: 16px;
          padding: 6px 10px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color);
          color: var(--primary-text-color);
        }
      </style>
      <div class="form">
        <label>
          Climate Entity (Valve / Thermostat)
          <select id="entity">
            <option value="">-- Select entity --</option>
            ${optionsHtml}
          </select>
        </label>
        <label>
          Card Title (optional)
          <input type="text" id="title" value="${this._config.title || ""}" placeholder="Auto from entity" />
        </label>
      </div>
    `;

    this.shadowRoot.getElementById("entity")?.addEventListener("change", (e) => {
      this._emitChange({ ...this._config, entity: e.target.value });
    });
    this.shadowRoot.getElementById("title")?.addEventListener("change", (e) => {
      const val = e.target.value.trim();
      const next = { ...this._config };
      if (val) next.title = val;
      else delete next.title;
      this._emitChange(next);
    });
  }
}

/* -------------------------------------------------------------------------- */
/* Card 3: Global Away Mode Card (Compact 1-row OFF, Expanded ON)             */
/* -------------------------------------------------------------------------- */

class NetatmoSchedulerAwayCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
  }

  static getConfigElement() {
    return document.createElement("netatmo-scheduler-away-card-editor");
  }

  static getStubConfig() {
    return { title: "Away Mode" };
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    const statusSensor = findAnyStatusSensor(this._hass);
    const isAway = Boolean(statusSensor?.attributes?.away_mode?.enabled);
    return isAway ? 3 : 1;
  }

  _callAway(enabled, temperature) {
    if (!this._hass) return;
    this._hass.callService(DOMAIN, "set_away_mode", {
      enabled,
      temperature,
    });
  }

  _render() {
    if (!this.shadowRoot) return;
    const statusSensor = findAnyStatusSensor(this._hass);
    const away = statusSensor?.attributes?.away_mode || {
      enabled: false,
      temperature: 13.0,
    };
    const isAway = Boolean(away.enabled);
    const temp = Number(away.temperature ?? 13.0);
    const title = this._config.title || "Away Mode";

    this.shadowRoot.innerHTML = `
      <style>
        :host { display: block; }
        ha-card {
          padding: ${isAway ? "16px" : "12px 16px"};
          transition: background-color 0.25s ease, border-color 0.25s ease;
          ${
            isAway
              ? "background-color: rgba(63, 81, 181, 0.12); border: 1px solid rgba(63, 81, 181, 0.42);"
              : ""
          }
        }
        .row {
          display: flex;
          align-items: center;
          justify-content: space-between;
          gap: 10px;
        }
        .title {
          font-size: 1.05rem;
          font-weight: 700;
          color: var(--primary-text-color);
        }
        .right {
          display: flex;
          align-items: center;
          gap: 8px;
        }
        .temp-pill {
          font-size: 0.85rem;
          font-weight: 700;
          padding: 6px 10px;
          border-radius: 10px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
        }
        .toggle-btn {
          min-width: 60px;
          min-height: 40px;
          border: none;
          border-radius: 12px;
          font-size: 0.82rem;
          font-weight: 700;
          cursor: pointer;
          padding: 0 14px;
        }
        .toggle-btn.on {
          background: var(--primary-color, #3f51b5);
          color: var(--text-primary-color, #fff);
        }
        .toggle-btn.off {
          background: var(--secondary-background-color);
          color: var(--secondary-text-color);
        }
        .stepper {
          display: flex;
          align-items: center;
          justify-content: space-between;
          background: var(--card-background-color, rgba(255,255,255,0.7));
          border-radius: 14px;
          padding: 8px;
          margin: 14px 0 12px;
        }
        .step-btn {
          width: 56px;
          height: 52px;
          border: none;
          border-radius: 12px;
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          font-size: 1.5rem;
          font-weight: 700;
          cursor: pointer;
        }
        .step-val {
          font-size: 1.75rem;
          font-weight: 700;
          color: var(--primary-text-color);
        }
        .status-pill {
          width: 100%;
          padding: 10px 12px;
          border-radius: 12px;
          background: rgba(63, 81, 181, 0.14);
          color: var(--primary-text-color);
          font-size: 0.86rem;
          font-weight: 600;
          box-sizing: border-box;
          text-align: center;
        }
      </style>

      <ha-card>
        <div class="row">
          <div class="title">🛡 ${title}</div>
          <div class="right">
            ${!isAway ? `<span class="temp-pill">${temp.toFixed(1)}°C</span>` : ""}
            <button class="toggle-btn ${isAway ? "on" : "off"}" id="away-toggle">
              ${isAway ? "ON" : "OFF"}
            </button>
          </div>
        </div>

        ${
          isAway
            ? `
          <div class="stepper">
            <button class="step-btn" id="away-minus">−</button>
            <div class="step-val">${temp.toFixed(1)}°C</div>
            <button class="step-btn" id="away-plus">+</button>
          </div>
          <div class="status-pill">
            Active — all enabled valves set to ${temp.toFixed(1)}°C
          </div>
        `
            : ""
        }
      </ha-card>
    `;

    this.shadowRoot.getElementById("away-toggle")?.addEventListener("click", () => {
      this._callAway(!isAway, temp);
    });
    this.shadowRoot.getElementById("away-minus")?.addEventListener("click", () => {
      const next = Math.max(5, Math.round((temp - 0.5) * 10) / 10);
      this._callAway(true, next);
    });
    this.shadowRoot.getElementById("away-plus")?.addEventListener("click", () => {
      const next = Math.min(30, Math.round((temp + 0.5) * 10) / 10);
      this._callAway(true, next);
    });
  }
}

class NetatmoSchedulerAwayCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
  }

  setConfig(config) {
    this._config = { ...config };
    this._render();
  }

  _render() {
    if (!this.shadowRoot) return;
    this.shadowRoot.innerHTML = `
      <style>
        .form { padding: 8px 0; }
        label { display: flex; flex-direction: column; gap: 6px; font-size: 0.9rem; }
        input {
          min-height: 44px;
          font-size: 16px;
          padding: 6px 10px;
          border-radius: 8px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color);
          color: var(--primary-text-color);
        }
      </style>
      <div class="form">
        <label>
          Card Title (optional)
          <input type="text" id="title" value="${this._config.title || ""}" placeholder="Away Mode" />
        </label>
      </div>
    `;
    this.shadowRoot.getElementById("title")?.addEventListener("change", (e) => {
      const val = e.target.value.trim();
      const next = { ...this._config };
      if (val) next.title = val;
      else delete next.title;
      this.dispatchEvent(
        new CustomEvent("config-changed", {
          detail: { config: next },
          bubbles: true,
          composed: true,
        })
      );
    });
  }
}

customElements.define("netatmo-scheduler-card", NetatmoSchedulerCard);
customElements.define("netatmo-scheduler-schedule-card", NetatmoSchedulerScheduleCard);
customElements.define("netatmo-scheduler-away-card", NetatmoSchedulerAwayCard);
customElements.define("netatmo-scheduler-card-editor", NetatmoSchedulerCardEditor);
customElements.define("netatmo-scheduler-away-card-editor", NetatmoSchedulerAwayCardEditor);

window.customCards = window.customCards || [];
window.customCards.push(
  {
    type: "netatmo-scheduler-card",
    name: "Netatmo Valve Card",
    description:
      "Current/Target temperatures, tap-to-override pop-up, 1-tap Quick Boost, and sync status.",
  },
  {
    type: "netatmo-scheduler-schedule-card",
    name: "Netatmo Schedule Card",
    description:
      "Two-color 24h timeline (<14°C blue, ≥14°C orange) and mobile-friendly daily schedule editor.",
  },
  {
    type: "netatmo-scheduler-away-card",
    name: "Netatmo Away Mode Card",
    description:
      "Global 'I am away' toggle that overrides all enabled valves to a target temperature.",
  }
);
