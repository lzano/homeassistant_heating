/* Netatmo Scheduler Lovelace Card (zero-dependency ES module Web Component) */

const DOMAIN = "netatmo_scheduler";

function tempToColor(temp) {
  if (temp <= 16.5) return "#4fc3f7";
  if (temp <= 18.5) return "#26a69a";
  if (temp <= 20.5) return "#ffb74d";
  if (temp <= 22.0) return "#ff8a65";
  return "#e57373";
}

function formatDuration(seconds) {
  if (seconds == null) return "";
  const mins = Math.max(0, Math.ceil(seconds / 60));
  if (mins < 60) return `${mins} min`;
  const h = Math.floor(mins / 60);
  const m = mins % 60;
  return m > 0 ? `${h}h ${m}m` : `${h}h`;
}

function timeToMinutes(hhmm) {
  const [h, m] = (hhmm || "00:00").split(":").map(Number);
  return (h || 0) * 60 + (m || 0);
}

class NetatmoSchedulerCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
    this._draftSlots = null;
    this._editorOpen = false;
    this._overrideTemp = null;
    this._overrideDuration = null;
    this._overrideDelay = null;
    this._lastEntity = null;
  }

  static getConfigElement() {
    return document.createElement("netatmo-scheduler-card-editor");
  }

  static getStubConfig() {
    return {
      entity: "",
      show_schedule: true,
    };
  }

  setConfig(config) {
    if (!config || !config.entity) {
      throw new Error("Please specify a climate 'entity' in the card configuration.");
    }
    this._config = {
      show_schedule: true,
      ...config,
    };
    if (this._lastEntity !== config.entity) {
      this._draftSlots = null;
      this._overrideTemp = null;
      this._overrideDuration = null;
      this._overrideDelay = null;
      this._lastEntity = config.entity;
    }
    this._render();
  }

  set hass(hass) {
    this._hass = hass;
    this._render();
  }

  getCardSize() {
    return this._config.show_schedule === false ? 4 : 6;
  }

  _findStatusSensor() {
    if (!this._hass || !this._config.entity) return null;
    const states = this._hass.states;
    for (const [eid, st] of Object.entries(states)) {
      if (
        eid.startsWith("sensor.") &&
        st.attributes &&
        st.attributes.target_entity_id === this._config.entity
      ) {
        return st;
      }
    }
    return null;
  }

  _callService(service, data) {
    if (!this._hass) return;
    this._hass.callService(DOMAIN, service, data);
  }

  _isHeating(climateState, currentTemp, targetTemp) {
    if (!climateState) return false;
    const action = climateState.attributes?.hvac_action;
    if (action) return action === "heating";
    if (
      climateState.state === "heat" &&
      currentTemp != null &&
      targetTemp != null
    ) {
      return Number(currentTemp) < Number(targetTemp);
    }
    return false;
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
        segments.push({
          start,
          end,
          temp: sorted[i].temperature,
        });
      }
    }
    return segments;
  }

  _render() {
    if (!this.shadowRoot || !this._config.entity) return;

    const climateState = this._hass?.states?.[this._config.entity] || null;
    const statusSensor = this._findStatusSensor();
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
      attrs.expected_temperature ??
      climateState?.attributes?.temperature ??
      null;
    const compensated = attrs.compensated_setpoint ?? null;

    const heating = this._isHeating(climateState, currentTemp, targetTemp);

    const enabled = attrs.enabled !== false;
    const syncStatus = attrs.sync_status || "unconfigured";
    const mode = statusSensor?.state || "unconfigured";
    const override = attrs.override || null;
    const slots = attrs.slots || [];
    const defaults = attrs.default_override || {
      temperature: 21.0,
      duration_minutes: 60,
      delay_minutes: 0,
    };

    if (this._overrideTemp === null) {
      this._overrideTemp = defaults.temperature ?? 21.0;
    }
    if (this._overrideDuration === null) {
      this._overrideDuration = defaults.duration_minutes ?? 60;
    }
    if (this._overrideDelay === null) {
      this._overrideDelay = defaults.delay_minutes ?? 0;
    }
    if (this._draftSlots === null) {
      this._draftSlots = slots.map((s) => ({ ...s }));
    }

    const now = new Date();
    const nowPct = ((now.getHours() * 60 + now.getMinutes()) / 1440) * 100;
    const segments = this._buildTimelineSegments(slots);

    const syncLabels = {
      synced: { text: "Synced", cls: "badge-ok" },
      reconciling: { text: "Reconciling", cls: "badge-warn" },
      mismatch_error: { text: "Mismatch", cls: "badge-err" },
      unavailable: { text: "Unavailable", cls: "badge-muted" },
      disabled: { text: "Disabled", cls: "badge-muted" },
      unconfigured: { text: "No Schedule", cls: "badge-muted" },
    };
    const syncBadge = syncLabels[syncStatus] || syncLabels.unconfigured;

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
        <div class="override-banner ${isPending ? "pending" : "active"}">
          <span>⏱ ${msg}</span>
          <button class="btn-small" id="cancel-override">Cancel</button>
        </div>
      `;
    }

    const showSchedule = this._config.show_schedule !== false;
    let scheduleHtml = "";
    if (showSchedule) {
      const barHtml =
        segments.length > 0
          ? segments
              .map((seg) => {
                const width = ((seg.end - seg.start) / 1440) * 100;
                return `<div class="seg" style="width:${width}%;background:${tempToColor(
                  seg.temp
                )}" title="${seg.temp}°C">${
                  width > 8 ? `${seg.temp}°` : ""
                }</div>`;
              })
              .join("")
          : `<div class="seg-empty">No daily slots configured</div>`;

      const editorRowsHtml = this._draftSlots
        .map(
          (slot, idx) => `
          <div class="slot-row">
            <input type="time" class="slot-time" data-idx="${idx}" value="${slot.time}" />
            <span class="arrow">→</span>
            <input type="number" class="slot-temp" data-idx="${idx}" value="${slot.temperature}" min="5" max="30" step="0.5" />
            <span class="unit">°C</span>
            <button class="btn-icon slot-del" data-idx="${idx}" title="Remove slot">✕</button>
          </div>`
        )
        .join("");

      scheduleHtml = `
        <div class="section">
          <div class="section-header">
            <span class="section-title">DAILY SCHEDULE (24H)</span>
            <button class="btn-link" id="toggle-editor">${
              this._editorOpen ? "Hide Editor ▲" : "Edit ▼"
            }</button>
          </div>
          <div class="timeline-wrap">
            <div class="timeline-bar">${barHtml}</div>
            <div class="now-marker" style="left:${nowPct}%" title="Now">▲</div>
            <div class="timeline-ticks">
              <span>00:00</span><span>06:00</span><span>12:00</span><span>18:00</span><span>24:00</span>
            </div>
          </div>
          ${
            this._editorOpen
              ? `
            <div class="slot-editor">
              ${editorRowsHtml || `<div class="muted">No slots yet. Add one below.</div>`}
              <div class="editor-actions">
                <button class="btn-secondary" id="add-slot">+ Add Slot</button>
                <button class="btn-primary" id="save-schedule">Save Schedule</button>
              </div>
            </div>`
              : ""
          }
        </div>
      `;
    }

    const compensatedNote =
      compensated != null &&
      targetTemp != null &&
      Math.abs(Number(compensated) - Number(targetTemp)) >= 0.1
        ? `<div class="sub-note">Valve setpoint: ${Number(compensated).toFixed(1)}°C</div>`
        : "";

    this.shadowRoot.innerHTML = `
      <style>
        :host {
          display: block;
        }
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
          gap: 8px;
          margin-bottom: 12px;
        }
        .title {
          font-size: 1.1rem;
          font-weight: 600;
          color: var(--primary-text-color);
          overflow: hidden;
          text-overflow: ellipsis;
          white-space: nowrap;
        }
        .controls {
          display: flex;
          align-items: center;
          gap: 6px;
          flex-shrink: 0;
        }
        .badge {
          font-size: 0.72rem;
          font-weight: 600;
          padding: 3px 8px;
          border-radius: 12px;
        }
        .badge-ok { background: rgba(76, 175, 80, 0.18); color: #2e7d32; }
        .badge-warn { background: rgba(255, 152, 0, 0.22); color: #ef6c00; }
        .badge-err { background: rgba(244, 67, 54, 0.2); color: #c62828; }
        .badge-muted { background: var(--secondary-background-color); color: var(--secondary-text-color); }
        .btn-icon {
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          border: none;
          border-radius: 8px;
          padding: 4px 8px;
          cursor: pointer;
          font-size: 0.85rem;
        }
        .btn-toggle {
          border: none;
          border-radius: 12px;
          padding: 4px 10px;
          font-size: 0.75rem;
          font-weight: 600;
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
          background: var(--card-background-color, rgba(255,255,255,0.65));
          border: 1px solid var(--divider-color, rgba(0,0,0,0.08));
          border-radius: 12px;
          padding: 10px 12px;
          text-align: center;
        }
        .temp-label {
          font-size: 0.72rem;
          font-weight: 600;
          letter-spacing: 0.05em;
          color: var(--secondary-text-color);
          text-transform: uppercase;
        }
        .temp-value {
          font-size: 1.85rem;
          font-weight: 700;
          line-height: 1.2;
          color: var(--primary-text-color);
          margin-top: 2px;
        }
        .ext-tag {
          font-size: 0.65rem;
          background: rgba(33, 150, 243, 0.16);
          color: #1976d2;
          padding: 1px 5px;
          border-radius: 6px;
          vertical-align: middle;
          margin-left: 4px;
        }
        .sub-note {
          font-size: 0.72rem;
          color: var(--secondary-text-color);
          margin-top: 2px;
        }

        .override-banner {
          display: flex;
          align-items: center;
          justify-content: space-between;
          padding: 8px 12px;
          border-radius: 10px;
          margin-bottom: 12px;
          font-size: 0.85rem;
          font-weight: 500;
        }
        .override-banner.active {
          background: rgba(255, 152, 0, 0.22);
          color: var(--primary-text-color);
        }
        .override-banner.pending {
          background: rgba(33, 150, 243, 0.16);
          color: var(--primary-text-color);
        }
        .btn-small {
          background: var(--card-background-color, #fff);
          border: 1px solid var(--divider-color, rgba(0,0,0,0.15));
          border-radius: 6px;
          padding: 3px 9px;
          cursor: pointer;
          font-size: 0.78rem;
          color: var(--primary-text-color);
        }

        .section {
          border-top: 1px solid var(--divider-color, rgba(0,0,0,0.08));
          padding-top: 10px;
          margin-top: 10px;
        }
        .section-header {
          display: flex;
          justify-content: space-between;
          align-items: center;
          margin-bottom: 8px;
        }
        .section-title {
          font-size: 0.72rem;
          font-weight: 700;
          letter-spacing: 0.05em;
          color: var(--secondary-text-color);
        }
        .btn-link {
          background: none;
          border: none;
          color: var(--primary-color);
          font-size: 0.8rem;
          font-weight: 600;
          cursor: pointer;
        }

        .override-grid {
          display: flex;
          flex-wrap: wrap;
          align-items: center;
          gap: 8px;
        }
        .stepper {
          display: inline-flex;
          align-items: center;
          gap: 6px;
          background: var(--secondary-background-color);
          border-radius: 8px;
          padding: 3px 6px;
        }
        .stepper span {
          font-weight: 600;
          min-width: 48px;
          text-align: center;
        }
        .field-inline {
          display: inline-flex;
          align-items: center;
          gap: 4px;
          font-size: 0.82rem;
          color: var(--secondary-text-color);
        }
        .field-inline input {
          width: 52px;
          padding: 4px;
          border-radius: 6px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color);
          color: var(--primary-text-color);
          text-align: center;
        }
        .btn-primary {
          background: var(--primary-color);
          color: var(--text-primary-color, #fff);
          border: none;
          border-radius: 8px;
          padding: 6px 12px;
          font-weight: 600;
          font-size: 0.82rem;
          cursor: pointer;
          margin-left: auto;
        }
        .btn-secondary {
          background: var(--secondary-background-color);
          color: var(--primary-text-color);
          border: none;
          border-radius: 8px;
          padding: 6px 12px;
          font-weight: 600;
          font-size: 0.82rem;
          cursor: pointer;
        }

        .timeline-wrap {
          position: relative;
          margin-bottom: 4px;
        }
        .timeline-bar {
          display: flex;
          height: 22px;
          border-radius: 8px;
          overflow: hidden;
          background: var(--secondary-background-color);
        }
        .seg {
          display: flex;
          align-items: center;
          justify-content: center;
          font-size: 0.7rem;
          font-weight: 600;
          color: #111;
          border-right: 1px solid rgba(255,255,255,0.4);
        }
        .seg-empty {
          width: 100%;
          text-align: center;
          font-size: 0.75rem;
          line-height: 22px;
          color: var(--secondary-text-color);
        }
        .now-marker {
          position: relative;
          width: 0;
          font-size: 0.7rem;
          line-height: 1;
          color: var(--primary-text-color);
          transform: translateX(-50%);
        }
        .timeline-ticks {
          display: flex;
          justify-content: space-between;
          font-size: 0.68rem;
          color: var(--secondary-text-color);
        }

        .slot-editor {
          margin-top: 10px;
          display: flex;
          flex-direction: column;
          gap: 6px;
        }
        .slot-row {
          display: flex;
          align-items: center;
          gap: 6px;
        }
        .slot-row input[type="time"],
        .slot-row input[type="number"] {
          padding: 4px 6px;
          border-radius: 6px;
          border: 1px solid var(--divider-color, #ccc);
          background: var(--card-background-color);
          color: var(--primary-text-color);
        }
        .slot-row input[type="number"] { width: 64px; }
        .editor-actions {
          display: flex;
          justify-content: space-between;
          margin-top: 6px;
        }
        .muted {
          font-size: 0.8rem;
          color: var(--secondary-text-color);
        }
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
          <div class="temp-box">
            <div class="temp-label">Target</div>
            <div class="temp-value">${
              targetTemp != null ? `${Number(targetTemp).toFixed(1)}°C` : "--"
            }</div>
            ${compensatedNote}
          </div>
        </div>

        ${overrideBannerHtml}

        <div class="section">
          <div class="section-header">
            <span class="section-title">QUICK OVERRIDE</span>
          </div>
          <div class="override-grid">
            <div class="stepper">
              <button class="btn-icon" id="temp-minus">-</button>
              <span id="temp-val">${Number(this._overrideTemp).toFixed(1)}°C</span>
              <button class="btn-icon" id="temp-plus">+</button>
            </div>
            <label class="field-inline">
              For
              <input type="number" id="ovr-dur" min="1" max="1440" value="${
                this._overrideDuration
              }" />m
            </label>
            <label class="field-inline">
              Delay
              <input type="number" id="ovr-delay" min="0" max="1440" value="${
                this._overrideDelay
              }" />m
            </label>
            <button class="btn-primary" id="apply-override">Apply</button>
          </div>
        </div>

        ${scheduleHtml}
      </ha-card>
    `;

    this._bindEvents(enabled, slots);
  }

  _bindEvents(enabled, liveSlots) {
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

    root.getElementById("cancel-override")?.addEventListener("click", () => {
      this._callService("cancel_override", { entity_id: this._config.entity });
    });

    root.getElementById("temp-minus")?.addEventListener("click", () => {
      this._overrideTemp = Math.max(5, Math.round((this._overrideTemp - 0.5) * 10) / 10);
      this._render();
    });

    root.getElementById("temp-plus")?.addEventListener("click", () => {
      this._overrideTemp = Math.min(30, Math.round((this._overrideTemp + 0.5) * 10) / 10);
      this._render();
    });

    root.getElementById("ovr-dur")?.addEventListener("change", (e) => {
      this._overrideDuration = Math.max(1, Number(e.target.value) || 60);
    });

    root.getElementById("ovr-delay")?.addEventListener("change", (e) => {
      this._overrideDelay = Math.max(0, Number(e.target.value) || 0);
    });

    root.getElementById("apply-override")?.addEventListener("click", () => {
      const dur = Math.max(1, Number(root.getElementById("ovr-dur")?.value) || 60);
      const delay = Math.max(0, Number(root.getElementById("ovr-delay")?.value) || 0);
      this._overrideDuration = dur;
      this._overrideDelay = delay;
      this._callService("set_override", {
        entity_id: this._config.entity,
        temperature: this._overrideTemp,
        duration_minutes: dur,
        delay_minutes: delay,
      });
    });

    root.getElementById("toggle-editor")?.addEventListener("click", () => {
      this._editorOpen = !this._editorOpen;
      if (this._editorOpen) {
        this._draftSlots = (liveSlots || []).map((s) => ({ ...s }));
      }
      this._render();
    });

    root.querySelectorAll(".slot-time").forEach((el) => {
      el.addEventListener("change", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots[idx].time = e.target.value;
      });
    });

    root.querySelectorAll(".slot-temp").forEach((el) => {
      el.addEventListener("change", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots[idx].temperature = Number(e.target.value);
      });
    });

    root.querySelectorAll(".slot-del").forEach((el) => {
      el.addEventListener("click", (e) => {
        const idx = Number(e.target.dataset.idx);
        this._draftSlots.splice(idx, 1);
        this._render();
      });
    });

    root.getElementById("add-slot")?.addEventListener("click", () => {
      this._draftSlots.push({ time: "12:00", temperature: 20.0 });
      this._render();
    });

    root.getElementById("save-schedule")?.addEventListener("click", () => {
      this._callService("set_schedule", {
        entity_id: this._config.entity,
        slots: this._draftSlots,
      });
      this._editorOpen = false;
      this._render();
    });
  }
}

class NetatmoSchedulerCardEditor extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._hass = null;
  }

  setConfig(config) {
    this._config = { show_schedule: true, ...config };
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
        label { display: flex; flex-direction: column; gap: 4px; font-size: 0.9rem; }
        label.row { flex-direction: row; align-items: center; gap: 8px; }
        select, input[type="text"] {
          padding: 6px 8px;
          border-radius: 6px;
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
        <label class="row">
          <input type="checkbox" id="show_schedule" ${
            this._config.show_schedule !== false ? "checked" : ""
          } />
          Show 24h schedule timeline & editor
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
    this.shadowRoot
      .getElementById("show_schedule")
      ?.addEventListener("change", (e) => {
        this._emitChange({ ...this._config, show_schedule: e.target.checked });
      });
  }
}

customElements.define("netatmo-scheduler-card", NetatmoSchedulerCard);
customElements.define("netatmo-scheduler-card-editor", NetatmoSchedulerCardEditor);

window.customCards = window.customCards || [];
window.customCards.push({
  type: "netatmo-scheduler-card",
  name: "Netatmo Scheduler Card",
  description:
    "Single-valve/thermostat schedule, timed override, external sensor, and sync card.",
});
