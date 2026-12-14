const MONTHS_DE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const MONTHS_EN = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

const CARE_LABELS_DE = {
  fertilize: "Düngen",
  prune: "Schneiden",
  scarify: "Vertikutieren",
  topdress_sand: "Sanden",
  lime: "Kalken",
  water: "Gießen",
  repot: "Umtopfen",
  overseed: "Nachsäen",
  protect: "Winterschutz",
  custom: "Sonstiges",
};

const PLANT_TYPE_LABELS_DE = {
  lawn: "Rasenfläche",
  hedge: "Hecke",
  tree: "Obstbaum / Baum",
  shrub: "Strauch / Rose",
  perennial: "Staude / Kräuter",
  vegetable: "Gemüse",
  houseplant: "Zimmerpflanze",
  custom: "Individuell",
};

const STATUS_LABELS_DE = {
  overdue: "Überfällig",
  due: "Fällig",
  upcoming: "Bald fällig",
  scheduled: "Geplant",
  completed: "Erledigt",
  skipped: "Übersprungen",
};

class PlantCarePanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._hass = null;
    this._data = null;
    this._tab = "overview";
    this._selectedPlantId = null;
    this._plantDetail = null;
    this._filterArea = "all";
    this._filterCareType = "all";
    this._search = "";
    this._calendarYear = new Date().getFullYear();
    this._calendarMonth = new Date().getMonth() + 1;
    this._calendarAllMonths = false;
    this._publicQuery = "";
    this._publicSource = "all";
    this._publicFilterPlants = true;
    this._publicResults = null;
    this._publicSearching = false;
    this._publicImportArea = "";
    this._editingPlant = null;
    this._rulesTouched = false;
    this._enriching = false;
    this._tplModal = null;
    this._completeModal = null;
    this._error = "";
    this._toast = "";
    this._loading = false;
  }

  set hass(hass) {
    const first = !this._hass;
    this._hass = hass;
    if (first && hass) {
      this._loadDashboard();
    }
  }

  set narrow(val) {
    this._narrow = val;
  }

  _esc(val) {
    return String(val ?? "")
      .replaceAll("&", "&amp;")
      .replaceAll("<", "&lt;")
      .replaceAll(">", "&gt;")
      .replaceAll('"', "&quot;")
      .replaceAll("'", "&#39;");
  }

  _formatError(err) {
    if (!err) return "Unbekannter Fehler";
    if (typeof err === "string") return err;
    if (typeof err.message === "string" && err.message) return err.message;
    if (err.error) return this._formatError(err.error);
    if (typeof err.body?.message === "string" && err.body.message) return err.body.message;
    try {
      const json = JSON.stringify(err);
      return json && json !== "{}" ? json : String(err);
    } catch {
      return String(err);
    }
  }

  async _ws(type, payload = {}) {
    return this._hass.callWS({ type: `plant_care_calendar/${type}`, ...payload });
  }

  _showToast(msg) {
    this._toast = msg;
    this._render();
    setTimeout(() => {
      if (this._toast === msg) {
        this._toast = "";
        this._render();
      }
    }, 3200);
  }

  async _loadDashboard() {
    this._loading = true;
    this._error = "";
    this._render();
    try {
      this._data = await this._ws("get_dashboard");
      if (this._selectedPlantId) {
        const exists = this._data.plants.some((p) => p.plant_id === this._selectedPlantId);
        if (exists) {
          this._plantDetail = await this._ws("get_plant_detail", {
            plant_id: this._selectedPlantId,
            year: this._calendarYear,
          });
        } else {
          this._selectedPlantId = null;
          this._plantDetail = null;
        }
      }
    } catch (err) {
      this._error = this._formatError(err);
    } finally {
      this._loading = false;
      this._render();
    }
  }

  async _openPlantDetail(plantId) {
    this._selectedPlantId = plantId;
    this._tab = "plant_detail";
    this._render();
    try {
      this._plantDetail = await this._ws("get_plant_detail", {
        plant_id: plantId,
        year: this._calendarYear,
      });
    } catch (err) {
      this._error = this._formatError(err);
    }
    this._render();
  }

  async _completeTask(task, note = "", amountUsed = "", performedAt = "") {
    try {
      const res = await this._ws("complete_task", {
        task_id: task.task_id,
        plant_id: task.plant_id,
        rule_id: task.rule_id,
        note,
        amount_used: amountUsed,
        performed_at: performedAt || undefined,
      });
      this._data = res.dashboard;
      this._completeModal = null;
      if (this._selectedPlantId === task.plant_id) {
        this._plantDetail = await this._ws("get_plant_detail", {
          plant_id: task.plant_id,
          year: this._calendarYear,
        });
      }
      this._showToast(`Erledigt: ${task.title}`);
    } catch (err) {
      this._error = this._formatError(err);
      this._render();
    }
  }

  async _skipTask(task, note = "Übersprungen") {
    try {
      const res = await this._ws("skip_task", {
        task_id: task.task_id,
        plant_id: task.plant_id,
        rule_id: task.rule_id,
        note,
      });
      this._data = res.dashboard;
      if (this._selectedPlantId === task.plant_id) {
        this._plantDetail = await this._ws("get_plant_detail", {
          plant_id: task.plant_id,
          year: this._calendarYear,
        });
      }
      this._showToast(`Übersprungen: ${task.title}`);
    } catch (err) {
      this._error = this._formatError(err);
      this._render();
    }
  }

  _findMatchingTemplates(name) {
    const q = String(name || "").trim().toLowerCase();
    if (q.length < 2 || !this._data?.templates) return [];
    const tokens = q.split(/\s+/).filter((w) => w.length >= 3);
    return this._data.templates
      .filter((t) => {
        const hay = `${t.name} ${t.description || ""}`.toLowerCase();
        return hay.includes(q) || tokens.some((tok) => hay.includes(tok));
      })
      .slice(0, 3);
  }

  _renderTemplateSuggestionsHtml(name) {
    const matches = this._findMatchingTemplates(name);
    if (!matches.length) return "";
    return `
      <div style="display:flex; flex-wrap:wrap; align-items:center; gap:6px; margin-bottom:10px; padding:8px 10px; border-radius:8px; background:rgba(102,187,106,0.1); border:1px solid rgba(102,187,106,0.3);">
        <span style="font-size:12px;">💡 Passende Vorlage gefunden:</span>
        ${matches
          .map(
            (m) =>
              `<button type="button" class="sm ep-apply-tpl" data-tpl-id="${this._esc(m.template_id)}">${this._esc(m.name)} (${m.rules.length} Regeln) übernehmen</button>`
          )
          .join("")}
      </div>
    `;
  }

  _calcDosagePreview(sqm, perSqm, text) {
    const a = parseFloat(sqm);
    const d = parseFloat(perSqm);
    if (!Number.isNaN(a) && a > 0 && !Number.isNaN(d) && d > 0) {
      const g = a * d;
      return g >= 1000 ? `${(g / 1000).toFixed(2).replace(/\.?0+$/, "")} kg` : `${Math.round(g)} g`;
    }
    return text || "—";
  }

  _render() {
    const months = this._data?.language === "en" ? MONTHS_EN : MONTHS_DE;
    const style = `
      <style>
        :host {
          display: block;
          min-height: 100vh;
          background: var(--primary-background-color, #11161b);
          color: var(--primary-text-color, #e6edf3);
          font-family: var(--paper-font-body1_-_font-family, Roboto, system-ui, sans-serif);
          padding: 16px 20px 48px;
          box-sizing: border-box;
        }
        * { box-sizing: border-box; }
        .wrap { max-width: 1280px; margin: 0 auto; }
        .topbar {
          display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between;
          gap: 12px; margin-bottom: 16px;
        }
        .brand { display: flex; align-items: center; gap: 10px; }
        .brand h1 { margin: 0; font-size: 22px; font-weight: 600; }
        .badge-pill {
          background: rgba(76, 175, 80, 0.18); color: #66bb6a;
          border: 1px solid rgba(76, 175, 80, 0.35);
          padding: 3px 10px; border-radius: 999px; font-size: 12px; font-weight: 600;
        }
        .tabs {
          display: flex; flex-wrap: wrap; gap: 8px;
          border-bottom: 1px solid var(--divider-color, rgba(255,255,255,0.12));
          padding-bottom: 10px; margin-bottom: 18px;
        }
        .tab-btn {
          background: var(--card-background-color, #1b222a);
          color: var(--primary-text-color, #e6edf3);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.14));
          padding: 8px 14px; border-radius: 8px; cursor: pointer; font-size: 14px; font-weight: 500;
        }
        .tab-btn.active {
          background: var(--primary-color, #2e7d32); color: #fff; border-color: transparent;
        }
        .banner-warn {
          background: rgba(255, 152, 0, 0.16);
          border: 1px solid rgba(255, 152, 0, 0.45);
          color: #ffb74d;
          padding: 10px 14px; border-radius: 10px; margin-bottom: 16px;
          display: flex; align-items: center; justify-content: space-between; gap: 12px;
        }
        .banner-err {
          background: rgba(244, 67, 54, 0.16);
          border: 1px solid rgba(244, 67, 54, 0.45);
          color: #ef9a9a;
          padding: 10px 14px; border-radius: 10px; margin-bottom: 16px;
        }
        .toast {
          position: fixed; bottom: 22px; right: 22px; z-index: 999;
          background: #2e7d32; color: #fff; padding: 10px 16px;
          border-radius: 10px; box-shadow: 0 6px 20px rgba(0,0,0,0.35); font-weight: 500;
        }
        .kpi-grid {
          display: grid; grid-template-columns: repeat(auto-fit, minmax(175px, 1fr));
          gap: 12px; margin-bottom: 18px;
        }
        .card {
          background: var(--card-background-color, #1b222a);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.1));
          border-radius: 12px; padding: 14px 16px;
        }
        .kpi-label { font-size: 12px; color: var(--secondary-text-color, #9aa4af); margin-bottom: 4px; }
        .kpi-val { font-size: 26px; font-weight: 700; }
        .kpi-overdue { color: #ef5350; }
        .kpi-due { color: #ffa726; }
        .kpi-ok { color: #66bb6a; }
        .toolbar {
          display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 14px;
        }
        input, select, textarea {
          background: var(--primary-background-color, #11161b);
          color: var(--primary-text-color, #e6edf3);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.2));
          border-radius: 8px; padding: 7px 10px; font-size: 14px; font-family: inherit;
        }
        button {
          background: var(--primary-color, #2e7d32); color: #fff;
          border: none; border-radius: 8px; padding: 7px 13px;
          cursor: pointer; font-size: 13px; font-weight: 500;
        }
        button.sec {
          background: transparent;
          color: var(--primary-text-color, #e6edf3);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.22));
        }
        button.danger { background: #c62828; }
        button.warn { background: #ef6c00; }
        button.sm { padding: 5px 10px; font-size: 12px; }
        .task-list { display: flex; flex-direction: column; gap: 10px; }
        .task-row {
          display: flex; flex-wrap: wrap; align-items: center; justify-content: space-between; gap: 12px;
          background: var(--card-background-color, #1b222a);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.1));
          border-left: 4px solid #66bb6a;
          border-radius: 10px; padding: 12px 14px;
        }
        .task-row.overdue { border-left-color: #ef5350; }
        .task-row.due { border-left-color: #ffa726; }
        .task-row.upcoming { border-left-color: #42a5f5; }
        .task-meta { font-size: 12px; color: var(--secondary-text-color, #9aa4af); margin-top: 4px; }
        .status-chip {
          display: inline-block; font-size: 11px; font-weight: 600;
          padding: 2px 8px; border-radius: 999px; margin-right: 6px;
        }
        .st-overdue { background: rgba(239,83,80,0.2); color: #ef5350; }
        .st-due { background: rgba(255,167,38,0.2); color: #ffb74d; }
        .st-upcoming { background: rgba(66,165,245,0.2); color: #64b5f6; }
        .st-scheduled { background: rgba(158,158,158,0.18); color: #b0bec5; }
        .st-completed { background: rgba(102,187,106,0.22); color: #81c784; }
        .st-skipped { background: rgba(144,164,174,0.22); color: #b0bec5; }
        .plant-grid {
          display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr));
          gap: 14px;
        }
        .plant-card { cursor: pointer; transition: border-color 0.15s; }
        .plant-card:hover { border-color: var(--primary-color, #66bb6a); }
        .matrix-wrap { overflow-x: auto; }
        table.matrix { width: 100%; border-collapse: collapse; font-size: 12px; }
        table.matrix th, table.matrix td {
          border: 1px solid var(--divider-color, rgba(255,255,255,0.1));
          padding: 6px 5px; text-align: center;
        }
        table.matrix td.rule-col, table.matrix th.rule-col { text-align: left; min-width: 190px; padding: 6px 10px; }
        .cell-overdue { background: rgba(239,83,80,0.35); color: #ffcdd2; font-weight: 700; }
        .cell-due { background: rgba(255,167,38,0.35); color: #ffe0b2; font-weight: 700; }
        .cell-upcoming { background: rgba(66,165,245,0.28); color: #bbdefb; font-weight: 600; }
        .cell-scheduled { background: rgba(102,187,106,0.22); color: #c8e6c9; }
        .cell-completed { background: rgba(46,125,50,0.65); color: #fff; font-weight: 700; }
        .cell-skipped { background: rgba(120,144,156,0.35); color: #eceff1; }
        .cell-active_season { background: rgba(102,187,106,0.08); color: #81c784; }
        .cell-inactive { color: var(--secondary-text-color, #666); }
        .modal-bg {
          position: fixed; inset: 0; background: rgba(0,0,0,0.65);
          display: flex; align-items: center; justify-content: center;
          padding: 16px; z-index: 1000;
        }
        .modal {
          background: var(--card-background-color, #1b222a);
          border: 1px solid var(--divider-color, rgba(255,255,255,0.16));
          border-radius: 14px; padding: 18px 20px; width: 100%; max-width: 760px;
          max-height: 90vh; overflow-y: auto;
        }
        .form-grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(200px, 1fr)); gap: 10px; }
        .field { display: flex; flex-direction: column; gap: 4px; margin-bottom: 10px; }
        .field label { font-size: 12px; color: var(--secondary-text-color, #9aa4af); }
        .month-checks { display: flex; flex-wrap: wrap; gap: 4px; }
        .m-pill {
          padding: 4px 8px; border-radius: 6px; font-size: 12px; cursor: pointer;
          border: 1px solid var(--divider-color, rgba(255,255,255,0.2));
          background: transparent; color: var(--primary-text-color, #e6edf3);
        }
        .m-pill.on { background: var(--primary-color, #2e7d32); color: #fff; border-color: transparent; }
        .link-btn {
          background: none; border: none; padding: 0; color: #81c784;
          cursor: pointer; font-weight: 600; font-size: inherit; text-decoration: underline;
        }
        .rule-box {
          border: 1px solid var(--divider-color, rgba(255,255,255,0.12));
          border-radius: 10px; padding: 10px 12px; margin-bottom: 10px;
          background: rgba(255,255,255,0.02);
        }
      </style>
    `;

    let body = "";
    if (!this._data && this._loading) {
      body = `<div class="card">Lade Pflanzenpflege Kalender…</div>`;
    } else if (!this._data) {
      body = `<div class="banner-err">Keine Daten geladen: ${this._esc(this._error || "Unbekannter Fehler")}</div>`;
    } else {
      body = `
        <div class="topbar">
          <div class="brand">
            <h1>🌿 Pflanzenpflege Kalender</h1>
            <span class="badge-pill">${this._data.counts.plants} Pflanzen · ${this._data.counts.open} ToDos · ${this._data.calendar_horizon_years || 3} Jahre</span>
          </div>
          <div style="display:flex; gap:8px; flex-wrap:wrap;">
            <button id="btn-open-public" class="sec">🌐 Öffentliche Quellen</button>
            <button id="btn-new-from-tpl">+ Aus Vorlage</button>
            <button id="btn-new-plant" class="sec">+ Eigene Pflanze</button>
          </div>
        </div>

        <div class="tabs">
          <button class="tab-btn ${this._tab === "overview" ? "active" : ""}" data-tab="overview">Übersicht & ToDo</button>
          <button class="tab-btn ${this._tab === "plants" ? "active" : ""}" data-tab="plants">Pflanzen & Bereiche</button>
          ${this._selectedPlantId ? `<button class="tab-btn ${this._tab === "plant_detail" ? "active" : ""}" data-tab="plant_detail">Detail: ${this._esc(this._plantDetail?.plant?.name || "Pflanze")}</button>` : ""}
          <button class="tab-btn ${this._tab === "calendar" ? "active" : ""}" data-tab="calendar">Mehrjahreskalender</button>
          <button class="tab-btn ${this._tab === "public" ? "active" : ""}" data-tab="public">Öffentliche Suche</button>
          <button class="tab-btn ${this._tab === "templates" ? "active" : ""}" data-tab="templates">Vorlagen & Backup</button>
        </div>

        ${this._error ? `<div class="banner-err">${this._esc(this._error)}</div>` : ""}
        ${this._data.weather_banner ? `<div class="banner-warn"><span>⚠️ <strong>Witterungshinweis:</strong> ${this._esc(this._data.weather_banner)}</span></div>` : ""}

        ${this._renderTabContent(months)}
      `;
    }

    const modalHtml = `${this._renderPlantModal(months)}${this._renderTemplateModal()}${this._renderCompleteModal()}`;
    const toastHtml = this._toast ? `<div class="toast">${this._esc(this._toast)}</div>` : "";

    this.shadowRoot.innerHTML = `${style}<div class="wrap">${body}</div>${modalHtml}${toastHtml}`;
    this._bindEvents();
  }

  _renderTabContent(months) {
    if (this._tab === "overview") return this._renderOverview();
    if (this._tab === "plants") return this._renderPlants();
    if (this._tab === "plant_detail") return this._renderPlantDetail(months);
    if (this._tab === "calendar") return this._renderCalendar(months);
    if (this._tab === "public") return this._renderPublicSearch();
    if (this._tab === "templates") return this._renderTemplatesAndBackup();
    return "";
  }

  _renderOverview() {
    const d = this._data;
    const filtered = d.open_tasks.filter((t) => {
      if (this._filterArea !== "all" && t.area_id !== this._filterArea) return false;
      if (this._filterCareType !== "all" && t.care_type !== this._filterCareType) return false;
      if (this._search) {
        const q = this._search.toLowerCase();
        if (!`${t.plant_name} ${t.title} ${t.area_name} ${t.product}`.toLowerCase().includes(q)) return false;
      }
      return true;
    });

    return `
      <div class="kpi-grid">
        <div class="card"><div class="kpi-label">Überfällig</div><div class="kpi-val kpi-overdue">${d.counts.overdue}</div></div>
        <div class="card"><div class="kpi-label">Aktuell fällig</div><div class="kpi-val kpi-due">${d.counts.due}</div></div>
        <div class="card"><div class="kpi-label">Bald fällig (Vorlauf)</div><div class="kpi-val">${d.counts.upcoming}</div></div>
        <div class="card"><div class="kpi-label">Gepflegte Pflanzen / Rasen</div><div class="kpi-val kpi-ok">${d.counts.plants}</div></div>
      </div>

      <div class="toolbar">
        <select id="flt-area">
          <option value="all">Alle Bereiche</option>
          ${d.areas.map((a) => `<option value="${this._esc(a.area_id)}" ${this._filterArea === a.area_id ? "selected" : ""}>${this._esc(a.name)}</option>`).join("")}
        </select>
        <select id="flt-care">
          <option value="all">Alle Pflegearten</option>
          ${Object.entries(CARE_LABELS_DE).map(([k, v]) => `<option value="${k}" ${this._filterCareType === k ? "selected" : ""}>${v}</option>`).join("")}
        </select>
        <input id="flt-search" type="search" placeholder="Suche nach Pflanze, Produkt…" value="${this._esc(this._search)}" />
      </div>

      <div class="task-list">
        ${
          filtered.length === 0
            ? `<div class="card">Aktuell keine offenen Pflege-Aufgaben im Filter.</div>`
            : filtered.map((t) => this._renderTaskRow(t, true)).join("")
        }
      </div>
    `;
  }

  _renderTaskRow(t, showPlantLink = true) {
    const dueInfo =
      t.days_until_due < 0
        ? `vor ${Math.abs(t.days_until_due)} Tagen (${t.due_date})`
        : t.days_until_due === 0
        ? `heute (${t.due_date})`
        : `in ${t.days_until_due} Tagen (${t.due_date})`;

    return `
      <div class="task-row ${this._esc(t.status)}">
        <div>
          <div>
            <span class="status-chip st-${this._esc(t.status)}">${this._esc(STATUS_LABELS_DE[t.status] || t.status)}</span>
            <strong>${this._esc(t.title)}</strong>
            ${showPlantLink ? ` · <button class="link-btn open-plant" data-plant-id="${this._esc(t.plant_id)}">${this._esc(t.plant_name)}</button> <span style="opacity:0.7">(${this._esc(t.area_name)})</span>` : ""}
          </div>
          <div class="task-meta">
            <span>📅 Fällig: ${this._esc(dueInfo)}</span>
            ${t.product ? ` · 🧪 ${this._esc(t.product)}` : ""}
            ${t.calculated_amount ? ` · ⚖️ <strong>${this._esc(t.calculated_amount)}</strong>` : ""}
            ${t.notes ? `<br/>📝 ${this._esc(t.notes)}` : ""}
            ${t.weather_hint ? `<br/>⚠️ <span style="color:#ffb74d">${this._esc(t.weather_hint)}</span>` : ""}
          </div>
        </div>
        <div style="display:flex; gap:6px; flex-wrap:wrap;">
          <button class="sm btn-complete" data-task-id="${this._esc(t.task_id)}">✓ Erledigt</button>
          <button class="sm sec btn-complete-note" data-task-id="${this._esc(t.task_id)}">✓ Mit Notiz</button>
          <button class="sm warn btn-skip" data-task-id="${this._esc(t.task_id)}">Überspringen</button>
        </div>
      </div>
    `;
  }

  _renderPlants() {
    const d = this._data;
    return `
      <div class="card" style="margin-bottom:16px;">
        <div style="display:flex; flex-wrap:wrap; align-items:center; justify-content:space-between; gap:10px;">
          <strong>Bereiche / Standorte</strong>
          <div style="display:flex; gap:8px;">
            <input id="new-area-name" type="text" placeholder="Neuer Bereich (z. B. Vorgarten)" />
            <button id="btn-add-area" class="sm">+ Bereich</button>
          </div>
        </div>
        <div style="display:flex; flex-wrap:wrap; gap:8px; margin-top:10px;">
          ${d.areas
            .map(
              (a) => `
            <span class="badge-pill" style="display:inline-flex; align-items:center; gap:6px;">
              ${this._esc(a.name)}
              ${d.areas.length > 1 ? `<button class="sm sec del-area" data-area-id="${this._esc(a.area_id)}" style="padding:0 5px; border:none;">×</button>` : ""}
            </span>`
            )
            .join("")}
        </div>
      </div>

      <div class="plant-grid">
        ${
          d.plants.length === 0
            ? `<div class="card">Noch keine Pflanzen angelegt. Nutze „+ Aus Vorlage“ oder „+ Eigene Pflanze“.</div>`
            : d.plants
                .map(
                  (p) => `
          <div class="card plant-card open-plant" data-plant-id="${this._esc(p.plant_id)}">
            <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px;">
              <div>
                <div style="font-size:17px; font-weight:600;">${this._esc(p.name)}</div>
                <div style="font-size:12px; color:var(--secondary-text-color);">
                  ${this._esc(p.area_name)} · ${this._esc(PLANT_TYPE_LABELS_DE[p.plant_type] || p.plant_type)}
                  ${p.area_sqm ? ` · ${p.area_sqm} m²` : ""}
                </div>
              </div>
              ${p.due_count > 0 ? `<span class="status-chip st-due">${p.due_count} fällig</span>` : `<span class="status-chip st-completed">OK</span>`}
            </div>
            <div style="margin-top:10px; font-size:13px;">
              ${
                p.next_task
                  ? `Nächste Tätigkeit: <strong>${this._esc(p.next_task.title)}</strong> (${this._esc(p.next_task.due_date)})`
                  : `Keine geplanten Tätigkeiten`
              }
            </div>
            <div style="margin-top:8px; font-size:12px; color:var(--secondary-text-color);">
              ${p.rules.length} Pflegeregel(n) · Klicken für Detailplan & 12-Monats-Matrix →
            </div>
          </div>`
                )
                .join("")
        }
      </div>
    `;
  }

  _renderPlantDetail(months) {
    if (!this._plantDetail) {
      return `<div class="card">Lade Pflanzendetails…</div>`;
    }
    const { plant, area_name, tasks, month_matrix, matrix_year, history } = this._plantDetail;
    const openTasks = tasks.filter((t) => ["overdue", "due", "upcoming"].includes(t.status));

    return `
      <div class="card" style="margin-bottom:16px;">
        <div style="display:flex; flex-wrap:wrap; justify-content:space-between; gap:12px; align-items:flex-start;">
          <div>
            <button class="sm sec" id="btn-back-plants" style="margin-bottom:8px;">← Zurück</button>
            <h2 style="margin:0 0 4px;">${this._esc(plant.name)}</h2>
            <div style="font-size:13px; color:var(--secondary-text-color);">
              Bereich: <strong>${this._esc(area_name)}</strong> · Typ: ${this._esc(PLANT_TYPE_LABELS_DE[plant.plant_type] || plant.plant_type)}
              ${plant.area_sqm ? ` · Fläche: <strong>${plant.area_sqm} m²</strong>` : ""}
            </div>
            ${plant.notes ? `<div style="margin-top:6px; font-size:13px;">${this._esc(plant.notes)}</div>` : ""}
          </div>
          <div style="display:flex; flex-wrap:wrap; gap:8px;">
            <button id="btn-edit-plant" class="sec">Bearbeiten</button>
            ${this._data?.public_sources?.openrouter ? `<button id="btn-detail-enrich">✨ KI-Regeln anreichern</button>` : ""}
            <button id="btn-save-as-tpl" class="sec">Als Vorlage speichern</button>
            <button id="btn-delete-plant" class="danger">Löschen</button>
          </div>
        </div>
      </div>

      <h3>1. Fällige & anstehende Aufgaben</h3>
      <div class="task-list" style="margin-bottom:18px;">
        ${
          openTasks.length === 0
            ? `<div class="card">Aktuell keine fälligen Aufgaben für ${this._esc(plant.name)}.</div>`
            : openTasks.map((t) => this._renderTaskRow(t, false)).join("")
        }
      </div>

      <div style="display:flex; align-items:center; justify-content:space-between; flex-wrap:wrap; gap:8px; margin-bottom:8px;">
        <h3 style="margin:0;">2. 12-Monats-Pflegeplan (${matrix_year})</h3>
        <div style="display:flex; gap:6px; align-items:center;">
          <button class="sm sec" id="matrix-prev-year">◀ ${matrix_year - 1}</button>
          <button class="sm sec" id="matrix-next-year">${matrix_year + 1} ▶</button>
        </div>
      </div>
      <div class="card matrix-wrap" style="margin-bottom:18px;">
        <table class="matrix">
          <thead>
            <tr>
              <th class="rule-col">Pflegemaßnahme</th>
              <th>Bedarf / Produkt</th>
              ${months.map((m) => `<th>${m}</th>`).join("")}
            </tr>
          </thead>
          <tbody>
            ${month_matrix
              .map(
                (row) => `
              <tr>
                <td class="rule-col"><strong>${this._esc(row.title)}</strong></td>
                <td style="text-align:left; font-size:11px;">${this._esc(row.calculated_amount || row.product || "—")}</td>
                ${[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12]
                  .map((m) => {
                    const st = row.months[String(m)] || "inactive";
                    const sym =
                      st === "completed"
                        ? "✓"
                        : st === "overdue"
                        ? "!"
                        : st === "due"
                        ? "●"
                        : st === "upcoming"
                        ? "◐"
                        : st === "scheduled"
                        ? "•"
                        : st === "skipped"
                        ? "–"
                        : st === "active_season"
                        ? "·"
                        : "";
                    return `<td class="cell-${this._esc(st)}" title="${this._esc(STATUS_LABELS_DE[st] || st)}">${sym}</td>`;
                  })
                  .join("")}
              </tr>`
              )
              .join("")}
          </tbody>
        </table>
        <div style="font-size:11px; color:var(--secondary-text-color); margin-top:8px;">
          Legende: ✓ Erledigt · ● Fällig · ! Überfällig · ◐ Vorlauf · • Geplant · · Aktive Saison · – Übersprungen
        </div>
      </div>

      <h3>3. Pflegehistorie & Details</h3>
      <div class="card">
        ${
          history.length === 0
            ? `<div>Noch keine erledigten oder übersprungenen Maßnahmen protokolliert.</div>`
            : `<table class="matrix" style="text-align:left;">
                <thead><tr><th>Datum</th><th style="text-align:left;">Maßnahme</th><th>Status</th><th>Menge</th><th style="text-align:left;">Notiz</th><th></th></tr></thead>
                <tbody>
                  ${history
                    .map(
                      (h) => `
                    <tr>
                      <td>${this._esc(h.performed_at)}</td>
                      <td style="text-align:left;">${this._esc(h.title)}</td>
                      <td><span class="status-chip st-${this._esc(h.action)}">${this._esc(STATUS_LABELS_DE[h.action] || h.action)}</span></td>
                      <td>${this._esc(h.amount_used || "—")}</td>
                      <td style="text-align:left;">${this._esc(h.note || "")}</td>
                      <td><button class="sm sec del-hist" data-entry-id="${this._esc(h.entry_id)}">×</button></td>
                    </tr>`
                    )
                    .join("")}
                </tbody>
              </table>`
        }
      </div>
    `;
  }

  _renderCalendar(months) {
    const d = this._data;
    const baseYear = new Date().getFullYear();
    const horizon = d.calendar_horizon_years || 3;
    const yearPills = [];
    for (let y = baseYear; y < baseYear + horizon; y += 1) {
      yearPills.push(y);
    }

    const filteredTasks = d.tasks.filter((t) => {
      if (this._calendarAllMonths) {
        const yStart = `${this._calendarYear}-01`;
        const yEnd = `${this._calendarYear}-12`;
        return t.window_start.slice(0, 7) <= yEnd && t.window_end.slice(0, 7) >= yStart;
      }
      const targetYm = `${this._calendarYear}-${String(this._calendarMonth).padStart(2, "0")}`;
      return t.window_start.slice(0, 7) <= targetYm && t.window_end.slice(0, 7) >= targetYm;
    });

    return `
      <div class="toolbar">
        <strong>Jahr (${horizon}-Jahres-Horizont):</strong>
        <button class="sm sec" id="cal-prev-year">◀</button>
        ${yearPills
          .map(
            (y) =>
              `<button class="m-pill ${this._calendarYear === y ? "on" : ""} cal-pick-year" data-y="${y}">${y}</button>`
          )
          .join("")}
        ${!yearPills.includes(this._calendarYear) ? `<span class="badge-pill">${this._calendarYear}</span>` : ""}
        <button class="sm sec" id="cal-next-year">▶</button>
        <button class="sm ${this._calendarAllMonths ? "" : "sec"}" id="cal-toggle-all-months">
          ${this._calendarAllMonths ? "Ganzes Jahr" : "Einzelmonat"}
        </button>
      </div>
      ${
        this._calendarAllMonths
          ? ""
          : `<div class="month-checks" style="margin-bottom:14px;">
              ${months
                .map(
                  (m, idx) =>
                    `<button class="m-pill ${this._calendarMonth === idx + 1 ? "on" : ""} cal-pick-month" data-m="${idx + 1}">${m}</button>`
                )
                .join("")}
            </div>`
      }
      <div class="task-list">
        ${
          filteredTasks.length === 0
            ? `<div class="card">Keine geplanten Pflegetermine im gewählten Zeitraum (${this._calendarYear}).</div>`
            : filteredTasks.map((t) => this._renderTaskRow(t, true)).join("")
        }
      </div>
    `;
  }

  _renderPublicSearch() {
    const d = this._data;
    const ps = d.public_sources || {};
    const areaId = this._publicImportArea || d.areas[0]?.area_id || "";
    const hits = this._publicResults?.hits || [];
    const errors = this._publicResults?.errors || {};

    return `
      <div class="card" style="margin-bottom:16px;">
        <h3 style="margin-top:0;">Pflanzenarten aus öffentlichen Quellen durchsuchen & importieren</h3>
        <p style="font-size:13px; color:var(--secondary-text-color); margin-top:4px;">
          Sofort ohne API-Key nutzbar: <strong>Wikipedia (DE/EN)</strong> & <strong>OpenPlantDB (45.000+ CC0-Arten)</strong>.
          Optional in den Integrations-Optionen aktivierbar:
          Perenual (${ps.perenual ? "aktiv" : "kein Key"}), OpenPlantbook (${ps.openplantbook ? "aktiv" : "keine Zugangsdaten"}).
        </p>
        <div class="toolbar" style="margin-bottom:6px;">
          <input id="pub-query" type="search" style="min-width:240px; flex:1;" placeholder="Pflanzenname suchen (z. B. Hortensie, Strawberry, Lavendel, Olive)…" value="${this._esc(this._publicQuery)}" />
          <select id="pub-source">
            <option value="all" ${this._publicSource === "all" ? "selected" : ""}>Alle aktiven Quellen</option>
            <option value="wikipedia" ${this._publicSource === "wikipedia" ? "selected" : ""}>Wikipedia (ohne Key)</option>
            <option value="openplantdb" ${this._publicSource === "openplantdb" ? "selected" : ""}>OpenPlantDB 45k (ohne Key)</option>
            ${ps.perenual ? `<option value="perenual" ${this._publicSource === "perenual" ? "selected" : ""}>Perenual API</option>` : ""}
            ${ps.openplantbook ? `<option value="openplantbook" ${this._publicSource === "openplantbook" ? "selected" : ""}>OpenPlantbook API</option>` : ""}
          </select>
          <select id="pub-area" title="Zielbereich für Direkt-Import">
            ${d.areas.map((a) => `<option value="${this._esc(a.area_id)}" ${areaId === a.area_id ? "selected" : ""}>Import in: ${this._esc(a.name)}</option>`).join("")}
          </select>
          <label style="display:inline-flex; align-items:center; gap:6px; font-size:12px; cursor:pointer;">
            <input id="pub-unfiltered" type="checkbox" ${!this._publicFilterPlants ? "checked" : ""} />
            Auch ungefiltert suchen
          </label>
          <button id="btn-pub-search">${this._publicSearching ? "Suche läuft…" : "Suchen"}</button>
        </div>
        <div style="font-size:11px; color:var(--secondary-text-color);">
          Wikipedia-Treffer werden automatisch auf Pflanzen, Sträucher, Bäume, Rasen & Sorten gefiltert (Personen, Filme, Orte & Tiere werden ausgeblendet).
        </div>
      </div>

      ${
        Object.keys(errors).length
          ? `<div class="banner-warn">Teilfehler bei Quellen: ${this._esc(Object.entries(errors).map(([k, v]) => `${k}: ${v}`).join(" | "))}</div>`
          : ""
      }

      <div class="plant-grid">
        ${
          this._publicSearching
            ? `<div class="card">Durchsuche öffentliche Pflanzenquellen…</div>`
            : this._publicResults === null
            ? `<div class="card">Gib oben einen Pflanzennamen ein (z. B. <em>Hortensie</em>, <em>Tomate</em>, <em>Lavendel</em> oder <em>Strawberry</em>), um Arten zu suchen und direkt als Pflegeplan zu übernehmen.</div>`
            : hits.length === 0
            ? `<div class="card">Keine Treffer gefunden. Probiere einen anderen Suchbegriff (bei OpenPlantDB auch englische Namen wie <em>strawberry</em> oder botanische Namen).</div>`
            : hits
                .map(
                  (h) => `
          <div class="card" style="display:flex; flex-direction:column; justify-content:space-between; gap:10px;">
            <div>
              <div style="display:flex; justify-content:space-between; align-items:flex-start; gap:8px;">
                <div>
                  <strong style="font-size:16px;">${this._esc(h.common_name)}</strong>
                  ${h.scientific_name ? `<div style="font-size:12px; font-style:italic; color:var(--secondary-text-color);">${this._esc(h.scientific_name)}</div>` : ""}
                </div>
                <span class="badge-pill">${this._esc(h.source)}</span>
              </div>
              ${h.image_url ? `<img src="${this._esc(h.image_url)}" alt="" style="width:100%; max-height:130px; object-fit:cover; border-radius:8px; margin-top:8px;" />` : ""}
              <div style="font-size:12px; color:var(--secondary-text-color); margin-top:6px;">
                Kategorie: ${this._esc(h.category || "—")}
              </div>
              <div style="font-size:12px; margin-top:6px;">
                ${this._esc(h.summary || "")}
              </div>
            </div>
            <div style="display:flex; gap:6px; flex-wrap:wrap; align-items:center;">
              <button class="sm pub-preview" data-source="${this._esc(h.source)}" data-sid="${this._esc(h.source_id)}">Vorschau & Anpassen</button>
              <button class="sm sec pub-import" data-source="${this._esc(h.source)}" data-sid="${this._esc(h.source_id)}">+ Direkt importieren</button>
              ${h.source_url ? `<a href="${this._esc(h.source_url)}" target="_blank" rel="noopener" style="font-size:11px; color:#81c784; margin-left:auto;">Quelle ↗</a>` : ""}
            </div>
          </div>`
                )
                .join("")
        }
      </div>
    `;
  }

  _renderTemplatesAndBackup() {
    const d = this._data;
    return `
      <h3>Kuratierte & eigene Vorlagen (${d.templates.length})</h3>
      <div class="plant-grid" style="margin-bottom:22px;">
        ${d.templates
          .map(
            (tpl) => `
          <div class="card">
            <div style="display:flex; justify-content:space-between; gap:8px;">
              <strong>${this._esc(tpl.name)}</strong>
              <span class="badge-pill">${tpl.is_builtin ? "Standard" : "Eigen"}</span>
            </div>
            <div style="font-size:12px; color:var(--secondary-text-color); margin:6px 0;">
              ${this._esc(tpl.description || "")}
            </div>
            <div style="font-size:12px; margin-bottom:10px;">
              ${tpl.rules.length} Regeln: ${this._esc(tpl.rules.map((r) => r.title).join(", "))}
            </div>
            <div style="display:flex; gap:8px;">
              <button class="sm use-tpl" data-tpl-id="${this._esc(tpl.template_id)}">+ Pflanze anlegen</button>
              ${!tpl.is_builtin ? `<button class="sm danger del-tpl" data-tpl-id="${this._esc(tpl.template_id)}">Löschen</button>` : ""}
            </div>
          </div>`
          )
          .join("")}
      </div>

      <div class="plant-grid">
        <div class="card">
          <h3>JSON-Backup Export & Import</h3>
          <p style="font-size:13px; color:var(--secondary-text-color);">Sichere alle Bereiche, Pflanzen, Regeln, eigene Vorlagen und die komplette Historie.</p>
          <div style="display:flex; gap:8px; margin-bottom:10px;">
            <button id="btn-export-backup">Backup herunterladen (.json)</button>
          </div>
          <div class="field">
            <label>Backup-JSON einfügen oder Datei wählen</label>
            <input id="file-import-backup" type="file" accept=".json,application/json" />
            <textarea id="txt-import-backup" rows="4" placeholder='{"plants": [...]}'></textarea>
          </div>
          <div style="display:flex; gap:8px;">
            <button id="btn-import-merge" class="sm">Importieren (Zusammenführen)</button>
            <button id="btn-import-replace" class="sm danger">Importieren (Ersetzen)</button>
          </div>
        </div>

        <div class="card">
          <h3>Planpaket importieren (Datei oder HTTPS-URL)</h3>
          <p style="font-size:13px; color:var(--secondary-text-color);">Lade geteilte Vorlagen-Pakete als neue Einträge in deine Vorlagen-Bibliothek.</p>
          <div class="field">
            <label>HTTPS-URL zum Planpaket (.json)</label>
            <input id="txt-pkg-url" type="url" placeholder="https://..." />
          </div>
          <div class="field">
            <label>Oder Planpaket-JSON direkt einfügen</label>
            <textarea id="txt-pkg-json" rows="4" placeholder='{"templates": [...]}'></textarea>
          </div>
          <button id="btn-import-pkg" class="sm">Planpaket importieren</button>
        </div>
      </div>
    `;
  }

  _renderPlantModal(months) {
    if (!this._editingPlant) return "";
    const p = this._editingPlant;
    const areas = this._data?.areas || [];
    return `
      <div class="modal-bg">
        <div class="modal">
          <h2 style="margin-top:0;">${p.plant_id ? "Pflanze bearbeiten" : "Neue Pflanze / Rasenfläche"}</h2>
          ${this._error ? `<div class="banner-err">${this._esc(this._error)}</div>` : ""}
          <div class="form-grid">
            <div class="field">
              <label>Name</label>
              <input id="ep-name" type="text" value="${this._esc(p.name)}" />
            </div>
            <div class="field">
              <label>Typ</label>
              <select id="ep-type">
                ${Object.entries(PLANT_TYPE_LABELS_DE)
                  .map(([k, v]) => `<option value="${k}" ${p.plant_type === k ? "selected" : ""}>${v}</option>`)
                  .join("")}
              </select>
            </div>
            <div class="field">
              <label>Bereich</label>
              <select id="ep-area">
                ${areas.map((a) => `<option value="${this._esc(a.area_id)}" ${p.area_id === a.area_id ? "selected" : ""}>${this._esc(a.name)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Fläche in m² (optional, für Dosier-Rechner)</label>
              <input id="ep-sqm" type="number" step="0.5" min="0" value="${p.area_sqm ?? ""}" />
            </div>
          </div>
          <div class="field">
            <label>Notizen</label>
            <input id="ep-notes" type="text" value="${this._esc(p.notes || "")}" />
          </div>

          <div id="ep-tpl-suggestions">${!p.plant_id ? this._renderTemplateSuggestionsHtml(p.name) : ""}</div>

          <div style="display:flex; flex-wrap:wrap; justify-content:space-between; align-items:center; gap:8px; margin:12px 0 8px;">
            <strong>Pflegeregeln (${p.rules.length})</strong>
            <div style="display:flex; flex-wrap:wrap; gap:6px; align-items:center;">
              ${
                this._data?.public_sources?.openrouter
                  ? p.plant_id || p.rules.length > 0
                    ? `<button type="button" id="ep-enrich-merge" class="sm sec" ${this._enriching ? "disabled" : ""}>${this._enriching ? "KI arbeitet…" : "✨ KI: Fehlende ergänzen"}</button>
                       <button type="button" id="ep-enrich-replace" class="sm" ${this._enriching ? "disabled" : ""}>${this._enriching ? "KI arbeitet…" : "✨ KI: Regeln neu generieren"}</button>`
                    : `<button type="button" id="ep-enrich-replace" class="sm" ${this._enriching ? "disabled" : ""}>${this._enriching ? "KI arbeitet…" : "✨ Regeln mit OpenRouter generieren"}</button>`
                  : `<span style="font-size:11px; color:var(--secondary-text-color);">OpenRouter optional in HA-Optionen aktivierbar</span>`
              }
              <button type="button" id="ep-add-rule" class="sm sec">+ Regel hinzufügen</button>
            </div>
          </div>
          ${p.rules
            .map(
              (r, idx) => `
            <div class="rule-box" data-ridx="${idx}">
              <div class="form-grid">
                <div class="field">
                  <label>Maßnahmentitel</label>
                  <input class="er-title" data-ridx="${idx}" type="text" value="${this._esc(r.title)}" />
                </div>
                <div class="field">
                  <label>Pflegeart</label>
                  <select class="er-care" data-ridx="${idx}">
                    ${Object.entries(CARE_LABELS_DE)
                      .map(([k, v]) => `<option value="${k}" ${r.care_type === k ? "selected" : ""}>${v}</option>`)
                      .join("")}
                  </select>
                </div>
                <div class="field">
                  <label>Planungsmodus</label>
                  <select class="er-mode" data-ridx="${idx}">
                    <option value="seasonal_windows" ${r.schedule_mode === "seasonal_windows" ? "selected" : ""}>Saisonfenster (Monate)</option>
                    <option value="interval" ${r.schedule_mode === "interval" ? "selected" : ""}>Intervall (alle X Tage)</option>
                  </select>
                </div>
                <div class="field">
                  <label>Vorlaufzeit ToDo (Tage)</label>
                  <input class="er-lead" data-ridx="${idx}" type="number" min="0" value="${r.lead_days ?? 7}" />
                </div>
              </div>

              ${
                r.schedule_mode === "interval"
                  ? `<div class="form-grid">
                      <div class="field">
                        <label>Intervall (Tage)</label>
                        <input class="er-interval" data-ridx="${idx}" type="number" min="1" value="${r.interval_days || 42}" />
                      </div>
                      <div class="field">
                        <label>Startdatum</label>
                        <input class="er-anchor" data-ridx="${idx}" type="date" value="${this._esc(r.anchor_date || "")}" />
                      </div>
                    </div>
                    <div class="field">
                      <label>Aktive Saison-Monate (außerhalb = Saisonpause)</label>
                      <div class="month-checks">
                        ${months
                          .map((m, mi) => {
                            const mon = mi + 1;
                            const on = (r.active_months || []).includes(mon);
                            return `<button type="button" class="m-pill ${on ? "on" : ""} er-act-m" data-ridx="${idx}" data-m="${mon}">${m}</button>`;
                          })
                          .join("")}
                      </div>
                    </div>`
                  : `<div class="field">
                      <label>Saisonfenster-Monate</label>
                      <div class="month-checks">
                        ${months
                          .map((m, mi) => {
                            const mon = mi + 1;
                            const on = (r.months || []).includes(mon);
                            return `<button type="button" class="m-pill ${on ? "on" : ""} er-win-m" data-ridx="${idx}" data-m="${mon}">${m}</button>`;
                          })
                          .join("")}
                      </div>
                    </div>
                    <div class="field" style="max-width:220px;">
                      <label>Wiederholung (alle X Jahre)</label>
                      <input class="er-repeat-years" data-ridx="${idx}" type="number" min="1" max="10" value="${r.repeat_years || 1}" />
                    </div>`
              }

              <div class="form-grid">
                <div class="field">
                  <label>Produkt / Dünger (optional)</label>
                  <input class="er-product" data-ridx="${idx}" type="text" value="${this._esc(r.product || "")}" />
                </div>
                <div class="field">
                  <label>Dosierung g/m² (Bedarf: ${this._esc(this._calcDosagePreview(p.area_sqm, r.dosage_per_sqm, r.dosage_text))})</label>
                  <input class="er-dosage" data-ridx="${idx}" type="number" step="0.5" min="0" value="${r.dosage_per_sqm ?? ""}" />
                </div>
                <div class="field">
                  <label>Alternativer Mengentext</label>
                  <input class="er-dtext" data-ridx="${idx}" type="text" value="${this._esc(r.dosage_text || "")}" />
                </div>
              </div>
              <div style="display:flex; justify-content:space-between; align-items:center; gap:8px;">
                <input class="er-notes" data-ridx="${idx}" type="text" style="flex:1;" placeholder="Hinweis zur Maßnahme…" value="${this._esc(r.notes || "")}" />
                <button type="button" class="sm danger er-del" data-ridx="${idx}">Entfernen</button>
              </div>
            </div>`
            )
            .join("")}

          <div style="display:flex; justify-content:flex-end; gap:8px; margin-top:14px;">
            <button id="ep-cancel" class="sec">Abbrechen</button>
            <button id="ep-save">Speichern</button>
          </div>
        </div>
      </div>
    `;
  }

  _renderTemplateModal() {
    if (!this._tplModal) return "";
    const templates = this._data?.templates || [];
    const areas = this._data?.areas || [];
    const sel = templates.find((t) => t.template_id === this._tplModal.template_id) || templates[0];
    return `
      <div class="modal-bg">
        <div class="modal" style="max-width:520px;">
          <h2 style="margin-top:0;">Pflanze / Rasen aus Vorlage anlegen</h2>
          <div class="field">
            <label>Vorlage</label>
            <select id="tm-tpl">
              ${templates.map((t) => `<option value="${this._esc(t.template_id)}" ${sel && t.template_id === sel.template_id ? "selected" : ""}>${this._esc(t.name)}</option>`).join("")}
            </select>
          </div>
          <div class="field">
            <label>Eigener Name (optional)</label>
            <input id="tm-name" type="text" value="${this._esc(this._tplModal.name || "")}" placeholder="${this._esc(sel?.name || "")}" />
          </div>
          <div class="form-grid">
            <div class="field">
              <label>Bereich</label>
              <select id="tm-area">
                ${areas.map((a) => `<option value="${this._esc(a.area_id)}" ${this._tplModal.area_id === a.area_id ? "selected" : ""}>${this._esc(a.name)}</option>`).join("")}
              </select>
            </div>
            <div class="field">
              <label>Fläche in m² (optional)</label>
              <input id="tm-sqm" type="number" step="0.5" min="0" value="${this._tplModal.area_sqm ?? sel?.default_area_sqm ?? ""}" />
            </div>
          </div>
          <div style="font-size:12px; color:var(--secondary-text-color); margin-bottom:12px;">
            Die Regeln werden als unabhängige Kopie übernommen und lassen sich danach beliebig anpassen.
          </div>
          <div style="display:flex; justify-content:flex-end; gap:8px;">
            <button id="tm-cancel" class="sec">Abbrechen</button>
            <button id="tm-create">Anlegen</button>
          </div>
        </div>
      </div>
    `;
  }

  _renderCompleteModal() {
    if (!this._completeModal) return "";
    const t = this._completeModal;
    return `
      <div class="modal-bg">
        <div class="modal" style="max-width:460px;">
          <h3 style="margin-top:0;">Aufgabe abschließen: ${this._esc(t.title)}</h3>
          <div class="field">
            <label>Erledigt am</label>
            <input id="cm-date" type="date" value="${new Date().toISOString().slice(0, 10)}" />
          </div>
          <div class="field">
            <label>Verwendete Menge (optional)</label>
            <input id="cm-amount" type="text" value="${this._esc(t.calculated_amount || "")}" />
          </div>
          <div class="field">
            <label>Notiz (optional)</label>
            <input id="cm-note" type="text" placeholder="z. B. nach Regen ausgebracht" />
          </div>
          <div style="display:flex; justify-content:flex-end; gap:8px;">
            <button id="cm-cancel" class="sec">Abbrechen</button>
            <button id="cm-save">Als erledigt speichern</button>
          </div>
        </div>
      </div>
    `;
  }

  _syncEditingPlantFromDom() {
    if (!this._editingPlant) return;
    const root = this.shadowRoot;
    this._editingPlant.name = root.querySelector("#ep-name")?.value ?? this._editingPlant.name;
    this._editingPlant.plant_type = root.querySelector("#ep-type")?.value ?? this._editingPlant.plant_type;
    this._editingPlant.area_id = root.querySelector("#ep-area")?.value ?? this._editingPlant.area_id;
    const sqmVal = root.querySelector("#ep-sqm")?.value;
    this._editingPlant.area_sqm = sqmVal ? parseFloat(sqmVal) : null;
    this._editingPlant.notes = root.querySelector("#ep-notes")?.value ?? "";

    this._editingPlant.rules.forEach((r, idx) => {
      r.title = root.querySelector(`.er-title[data-ridx="${idx}"]`)?.value ?? r.title;
      r.care_type = root.querySelector(`.er-care[data-ridx="${idx}"]`)?.value ?? r.care_type;
      r.schedule_mode = root.querySelector(`.er-mode[data-ridx="${idx}"]`)?.value ?? r.schedule_mode;
      r.lead_days = parseInt(root.querySelector(`.er-lead[data-ridx="${idx}"]`)?.value || "7", 10);
      const intEl = root.querySelector(`.er-interval[data-ridx="${idx}"]`);
      if (intEl) r.interval_days = parseInt(intEl.value || "30", 10);
      const repEl = root.querySelector(`.er-repeat-years[data-ridx="${idx}"]`);
      if (repEl) r.repeat_years = Math.max(1, parseInt(repEl.value || "1", 10));
      const ancEl = root.querySelector(`.er-anchor[data-ridx="${idx}"]`);
      if (ancEl) r.anchor_date = ancEl.value || null;
      r.product = root.querySelector(`.er-product[data-ridx="${idx}"]`)?.value ?? "";
      const dosVal = root.querySelector(`.er-dosage[data-ridx="${idx}"]`)?.value;
      r.dosage_per_sqm = dosVal ? parseFloat(dosVal) : null;
      r.dosage_text = root.querySelector(`.er-dtext[data-ridx="${idx}"]`)?.value ?? "";
      r.notes = root.querySelector(`.er-notes[data-ridx="${idx}"]`)?.value ?? "";
    });
  }

  _bindEvents() {
    const root = this.shadowRoot;

    root.querySelectorAll(".tab-btn").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._tab = btn.dataset.tab;
        this._render();
      })
    );

    root.querySelector("#flt-area")?.addEventListener("change", (e) => {
      this._filterArea = e.target.value;
      this._render();
    });
    root.querySelector("#flt-care")?.addEventListener("change", (e) => {
      this._filterCareType = e.target.value;
      this._render();
    });
    root.querySelector("#flt-search")?.addEventListener("input", (e) => {
      this._search = e.target.value;
      this._render();
    });

    root.querySelectorAll(".open-plant").forEach((el) =>
      el.addEventListener("click", () => this._openPlantDetail(el.dataset.plantId))
    );

    root.querySelector("#btn-back-plants")?.addEventListener("click", () => {
      this._tab = "plants";
      this._render();
    });

    root.querySelectorAll(".btn-complete").forEach((btn) =>
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const task = this._data.tasks.find((t) => t.task_id === btn.dataset.taskId);
        if (task) this._completeTask(task);
      })
    );
    root.querySelectorAll(".btn-complete-note").forEach((btn) =>
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const task = this._data.tasks.find((t) => t.task_id === btn.dataset.taskId);
        if (task) {
          this._completeModal = task;
          this._render();
        }
      })
    );
    root.querySelectorAll(".btn-skip").forEach((btn) =>
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const task = this._data.tasks.find((t) => t.task_id === btn.dataset.taskId);
        if (task) this._skipTask(task);
      })
    );

    root.querySelector("#cm-cancel")?.addEventListener("click", () => {
      this._completeModal = null;
      this._render();
    });
    root.querySelector("#cm-save")?.addEventListener("click", () => {
      const task = this._completeModal;
      if (!task) return;
      this._completeTask(
        task,
        root.querySelector("#cm-note")?.value || "",
        root.querySelector("#cm-amount")?.value || "",
        root.querySelector("#cm-date")?.value || ""
      );
    });

    // Areas
    root.querySelector("#btn-add-area")?.addEventListener("click", async () => {
      const name = root.querySelector("#new-area-name")?.value?.trim();
      if (!name) return;
      const res = await this._ws("upsert_area", { name });
      this._data = res.dashboard;
      this._showToast(`Bereich „${name}“ angelegt`);
    });
    root.querySelectorAll(".del-area").forEach((btn) =>
      btn.addEventListener("click", async () => {
        this._data = await this._ws("delete_area", { area_id: btn.dataset.areaId });
        this._render();
      })
    );

    // New from template modal
    const openTpl = (tplId) => {
      const firstTpl = tplId || this._data.templates[0]?.template_id;
      this._tplModal = {
        template_id: firstTpl,
        area_id: this._data.areas[0]?.area_id || "garden",
        name: "",
        area_sqm: null,
      };
      this._render();
    };
    root.querySelector("#btn-new-from-tpl")?.addEventListener("click", () => openTpl());
    root.querySelectorAll(".use-tpl").forEach((b) =>
      b.addEventListener("click", () => openTpl(b.dataset.tplId))
    );
    root.querySelector("#tm-tpl")?.addEventListener("change", (e) => {
      this._tplModal.template_id = e.target.value;
      const tpl = this._data.templates.find((t) => t.template_id === e.target.value);
      this._tplModal.area_sqm = tpl?.default_area_sqm ?? null;
      this._render();
    });
    root.querySelector("#tm-cancel")?.addEventListener("click", () => {
      this._tplModal = null;
      this._render();
    });
    root.querySelector("#tm-create")?.addEventListener("click", async () => {
      const sqmRaw = root.querySelector("#tm-sqm")?.value;
      const res = await this._ws("instantiate_template", {
        template_id: root.querySelector("#tm-tpl").value,
        name: root.querySelector("#tm-name").value,
        area_id: root.querySelector("#tm-area").value,
        area_sqm: sqmRaw ? parseFloat(sqmRaw) : null,
      });
      this._data = res.dashboard;
      this._tplModal = null;
      this._openPlantDetail(res.plant.plant_id);
      this._showToast(`Pflanze „${res.plant.name}“ angelegt`);
    });

    // New / Edit custom plant modal
    const cloneStarterRules = (ptype) => {
      const map = this._data?.starter_rules_by_type || {};
      const src = map[ptype] || map.custom || [
        {
          care_type: "fertilize",
          title: "Düngen",
          schedule_mode: "seasonal_windows",
          months: [4, 7],
          active_months: [3, 4, 5, 6, 7, 8, 9],
          interval_days: 42,
          lead_days: this._data.default_lead_days || 7,
          product: "",
          dosage_per_sqm: null,
          dosage_text: "",
          notes: "",
        },
      ];
      return JSON.parse(JSON.stringify(src));
    };

    const bindSuggestionPills = () => {
      root.querySelectorAll(".ep-apply-tpl").forEach((btn) =>
        btn.addEventListener("click", () => {
          this._syncEditingPlantFromDom();
          const tpl = this._data.templates.find((t) => t.template_id === btn.dataset.tplId);
          if (!tpl) return;
          this._editingPlant.plant_type = tpl.plant_type;
          if (!this._editingPlant.name?.trim()) this._editingPlant.name = tpl.name;
          if (!this._editingPlant.notes?.trim() && tpl.description) this._editingPlant.notes = tpl.description;
          if (!this._editingPlant.area_sqm && tpl.default_area_sqm) this._editingPlant.area_sqm = tpl.default_area_sqm;
          this._editingPlant.rules = JSON.parse(JSON.stringify(tpl.rules)).map((r, i) => ({
            ...r,
            rule_id: `tpl_${Date.now()}_${i}`,
          }));
          this._rulesTouched = true;
          this._showToast(`Vorlage „${tpl.name}“ übernommen`);
        })
      );
    };
    bindSuggestionPills();

    root.querySelector("#ep-name")?.addEventListener("input", (e) => {
      const box = root.querySelector("#ep-tpl-suggestions");
      if (box && !this._editingPlant?.plant_id) {
        box.innerHTML = this._renderTemplateSuggestionsHtml(e.target.value);
        bindSuggestionPills();
      }
    });

    root.querySelector("#ep-type")?.addEventListener("change", (e) => {
      this._syncEditingPlantFromDom();
      if (!this._editingPlant.plant_id && !this._rulesTouched) {
        this._editingPlant.rules = cloneStarterRules(e.target.value);
        this._render();
      }
    });

    const runOpenRouterEnrich = async (mode) => {
      this._syncEditingPlantFromDom();
      if (!this._editingPlant.name?.trim()) {
        this._error = "Bitte zuerst einen Pflanzennamen eingeben, damit OpenRouter passende Regeln erstellen kann.";
        this._render();
        return;
      }
      this._enriching = true;
      this._error = "";
      this._render();
      try {
        const payload = {
          name: this._editingPlant.name,
          plant_type: this._editingPlant.plant_type || "custom",
          notes: this._editingPlant.notes || "",
          existing_rules: this._editingPlant.rules || [],
          mode,
        };
        if (this._editingPlant.area_id) payload.area_id = this._editingPlant.area_id;
        if (this._editingPlant.area_sqm !== null && this._editingPlant.area_sqm !== undefined) {
          payload.area_sqm = this._editingPlant.area_sqm;
        }
        const res = await this._ws("enrich_plant_rules", payload);
        this._editingPlant.plant_type = res.plant_type || this._editingPlant.plant_type;
        if (res.notes && (!this._editingPlant.notes?.trim() || mode === "replace")) {
          this._editingPlant.notes = res.notes;
        }
        this._editingPlant.rules = res.rules;
        this._rulesTouched = true;
        this._showToast(`KI-Regeln geladen (${res.model_used})`);
      } catch (err) {
        this._error = this._formatError(err);
      } finally {
        this._enriching = false;
        this._render();
      }
    };
    root.querySelector("#ep-enrich-replace")?.addEventListener("click", () => runOpenRouterEnrich("replace"));
    root.querySelector("#ep-enrich-merge")?.addEventListener("click", () => runOpenRouterEnrich("merge"));

    root.querySelector("#btn-new-plant")?.addEventListener("click", () => {
      this._rulesTouched = false;
      this._editingPlant = {
        plant_id: null,
        name: "",
        plant_type: "shrub",
        area_id: this._data.areas[0]?.area_id || "garden",
        area_sqm: null,
        notes: "",
        rules: cloneStarterRules("shrub"),
      };
      this._render();
    });
    root.querySelector("#btn-edit-plant")?.addEventListener("click", () => {
      this._rulesTouched = true;
      this._editingPlant = JSON.parse(JSON.stringify(this._plantDetail.plant));
      this._render();
    });
    root.querySelector("#btn-detail-enrich")?.addEventListener("click", () => {
      this._rulesTouched = true;
      this._editingPlant = JSON.parse(JSON.stringify(this._plantDetail.plant));
      this._render();
    });
    root.querySelector("#ep-cancel")?.addEventListener("click", () => {
      this._editingPlant = null;
      this._render();
    });
    root.querySelector("#ep-add-rule")?.addEventListener("click", () => {
      this._syncEditingPlantFromDom();
      this._rulesTouched = true;
      this._editingPlant.rules.push({
        care_type: "prune",
        title: "Schneiden",
        schedule_mode: "seasonal_windows",
        months: [3],
        active_months: [3, 4, 5, 6, 7, 8, 9],
        interval_days: 42,
        lead_days: this._data.default_lead_days || 7,
        product: "",
        dosage_per_sqm: null,
        dosage_text: "",
        notes: "",
      });
      this._render();
    });
    root.querySelectorAll(".er-title, .er-care, .er-interval, .er-product, .er-dosage, .er-dtext, .er-notes").forEach((el) =>
      el.addEventListener("change", () => {
        this._rulesTouched = true;
      })
    );
    root.querySelectorAll(".er-mode").forEach((sel) =>
      sel.addEventListener("change", () => {
        this._syncEditingPlantFromDom();
        this._rulesTouched = true;
        this._render();
      })
    );
    root.querySelectorAll(".er-win-m").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._syncEditingPlantFromDom();
        this._rulesTouched = true;
        const r = this._editingPlant.rules[Number(btn.dataset.ridx)];
        const m = Number(btn.dataset.m);
        r.months = r.months || [];
        r.months = r.months.includes(m) ? r.months.filter((x) => x !== m) : [...r.months, m].sort((a, b) => a - b);
        this._render();
      })
    );
    root.querySelectorAll(".er-act-m").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._syncEditingPlantFromDom();
        this._rulesTouched = true;
        const r = this._editingPlant.rules[Number(btn.dataset.ridx)];
        const m = Number(btn.dataset.m);
        r.active_months = r.active_months || [];
        r.active_months = r.active_months.includes(m)
          ? r.active_months.filter((x) => x !== m)
          : [...r.active_months, m].sort((a, b) => a - b);
        this._render();
      })
    );
    root.querySelectorAll(".er-del").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._syncEditingPlantFromDom();
        this._rulesTouched = true;
        this._editingPlant.rules.splice(Number(btn.dataset.ridx), 1);
        this._render();
      })
    );
    root.querySelector("#ep-save")?.addEventListener("click", async () => {
      this._syncEditingPlantFromDom();
      if (!this._editingPlant.name?.trim()) {
        this._error = "Bitte einen Namen für die Pflanze angeben.";
        this._render();
        return;
      }
      const res = await this._ws("upsert_plant", { plant: this._editingPlant });
      this._data = res.dashboard;
      this._editingPlant = null;
      await this._openPlantDetail(res.plant.plant_id);
      this._showToast(`Gespeichert: ${res.plant.name}`);
    });

    // Plant detail actions
    root.querySelector("#btn-save-as-tpl")?.addEventListener("click", async () => {
      const p = this._plantDetail.plant;
      const res = await this._ws("save_plant_as_template", {
        plant_id: p.plant_id,
        template_name: `${p.name} (Vorlage)`,
      });
      this._data = res.dashboard;
      this._showToast("Als eigene Vorlage gespeichert");
    });
    root.querySelector("#btn-delete-plant")?.addEventListener("click", async () => {
      const p = this._plantDetail.plant;
      this._data = await this._ws("delete_plant", { plant_id: p.plant_id });
      this._selectedPlantId = null;
      this._plantDetail = null;
      this._tab = "plants";
      this._showToast(`Gelöscht: ${p.name}`);
    });
    root.querySelectorAll(".del-hist").forEach((btn) =>
      btn.addEventListener("click", async () => {
        this._data = await this._ws("delete_history", { entry_id: btn.dataset.entryId });
        if (this._selectedPlantId) {
          this._plantDetail = await this._ws("get_plant_detail", {
            plant_id: this._selectedPlantId,
            year: this._calendarYear,
          });
        }
        this._render();
      })
    );

    // Calendar controls
    root.querySelector("#cal-prev-year")?.addEventListener("click", () => {
      this._calendarYear -= 1;
      this._render();
    });
    root.querySelector("#cal-next-year")?.addEventListener("click", () => {
      this._calendarYear += 1;
      this._render();
    });
    root.querySelectorAll(".cal-pick-year").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._calendarYear = Number(btn.dataset.y);
        this._render();
      })
    );
    root.querySelector("#cal-toggle-all-months")?.addEventListener("click", () => {
      this._calendarAllMonths = !this._calendarAllMonths;
      this._render();
    });
    root.querySelectorAll(".cal-pick-month").forEach((btn) =>
      btn.addEventListener("click", () => {
        this._calendarMonth = Number(btn.dataset.m);
        this._render();
      })
    );

    // Matrix year navigation on plant detail
    root.querySelector("#matrix-prev-year")?.addEventListener("click", () => {
      this._calendarYear -= 1;
      if (this._selectedPlantId) this._openPlantDetail(this._selectedPlantId);
    });
    root.querySelector("#matrix-next-year")?.addEventListener("click", () => {
      this._calendarYear += 1;
      if (this._selectedPlantId) this._openPlantDetail(this._selectedPlantId);
    });

    // Public sources tab & search
    root.querySelector("#btn-open-public")?.addEventListener("click", () => {
      this._tab = "public";
      this._render();
    });
    root.querySelector("#pub-source")?.addEventListener("change", (e) => {
      this._publicSource = e.target.value;
    });
    root.querySelector("#pub-area")?.addEventListener("change", (e) => {
      this._publicImportArea = e.target.value;
    });
    root.querySelector("#pub-unfiltered")?.addEventListener("change", (e) => {
      this._publicFilterPlants = !e.target.checked;
    });
    const runPublicSearch = async () => {
      const q = root.querySelector("#pub-query")?.value?.trim() ?? this._publicQuery.trim();
      const src = root.querySelector("#pub-source")?.value ?? this._publicSource;
      const unfiltered = root.querySelector("#pub-unfiltered")?.checked ?? !this._publicFilterPlants;
      this._publicQuery = q;
      this._publicSource = src;
      this._publicFilterPlants = !unfiltered;
      if (!q) return;
      this._publicSearching = true;
      this._error = "";
      this._render();
      try {
        const wsPayload = {
          query: q,
          source: src,
          limit: 10,
          ...(this._publicFilterPlants ? {} : { filter_plants: false }),
        };
        try {
          this._publicResults = await this._ws("search_public_plants", wsPayload);
        } catch (firstErr) {
          const msg = firstErr?.message || String(firstErr);
          if (msg.includes("filter_plants")) {
            this._publicResults = await this._ws("search_public_plants", { query: q, source: src, limit: 10 });
            this._error = "Hinweis: Das HA-Backend läuft noch auf einer älteren Version – bitte Home Assistant einmal komplett neu starten.";
          } else {
            throw firstErr;
          }
        }
      } catch (err) {
        this._error = this._formatError(err);
      } finally {
        this._publicSearching = false;
        this._render();
      }
    };
    root.querySelector("#btn-pub-search")?.addEventListener("click", runPublicSearch);
    root.querySelector("#pub-query")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") runPublicSearch();
    });
    root.querySelectorAll(".pub-preview").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const res = await this._ws("preview_public_plant", {
            source: btn.dataset.source,
            source_id: btn.dataset.sid,
          });
          const draft = res.draft;
          this._editingPlant = {
            plant_id: null,
            name: draft.name,
            plant_type: draft.plant_type,
            area_id: this._publicImportArea || this._data.areas[0]?.area_id || "garden",
            area_sqm: null,
            notes: draft.notes,
            source_template_id: `${draft.source}:${draft.source_id}`,
            rules: draft.rules,
          };
          this._render();
        } catch (err) {
          this._error = this._formatError(err);
          this._render();
        }
      })
    );
    root.querySelectorAll(".pub-import").forEach((btn) =>
      btn.addEventListener("click", async () => {
        try {
          const areaId = root.querySelector("#pub-area")?.value || this._publicImportArea || this._data.areas[0]?.area_id;
          const res = await this._ws("import_public_plant", {
            source: btn.dataset.source,
            source_id: btn.dataset.sid,
            area_id: areaId,
          });
          this._data = res.dashboard;
          await this._openPlantDetail(res.plant.plant_id);
          this._showToast(`Importiert: ${res.plant.name}`);
        } catch (err) {
          this._error = this._formatError(err);
          this._render();
        }
      })
    );

    // Templates & backup
    root.querySelectorAll(".del-tpl").forEach((btn) =>
      btn.addEventListener("click", async () => {
        this._data = await this._ws("delete_template", { template_id: btn.dataset.tplId });
        this._render();
      })
    );
    root.querySelector("#btn-export-backup")?.addEventListener("click", async () => {
      const backup = await this._ws("export_backup");
      const blob = new Blob([JSON.stringify(backup, null, 2)], { type: "application/json" });
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `plant-care-backup-${backup.exported_at || "export"}.json`;
      a.click();
      URL.revokeObjectURL(url);
    });
    root.querySelector("#file-import-backup")?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      const text = await file.text();
      const ta = root.querySelector("#txt-import-backup");
      if (ta) ta.value = text;
    });
    const runBackupImport = async (mode) => {
      try {
        const raw = root.querySelector("#txt-import-backup")?.value || "";
        const payload = JSON.parse(raw);
        const res = await this._ws("import_backup", { payload, mode });
        this._data = res.dashboard;
        this._showToast(`Backup importiert (${res.imported.plants} Pflanzen)`);
      } catch (err) {
        this._error = this._formatError(err);
        this._render();
      }
    };
    root.querySelector("#btn-import-merge")?.addEventListener("click", () => runBackupImport("merge"));
    root.querySelector("#btn-import-replace")?.addEventListener("click", () => runBackupImport("replace"));

    root.querySelector("#btn-import-pkg")?.addEventListener("click", async () => {
      try {
        const url = root.querySelector("#txt-pkg-url")?.value?.trim();
        const raw = root.querySelector("#txt-pkg-json")?.value?.trim();
        const res = await this._ws("import_plan_package", {
          url: url || undefined,
          payload: raw ? JSON.parse(raw) : undefined,
        });
        this._data = res.dashboard;
        this._showToast(`Planpaket importiert (${res.imported_count} Vorlagen)`);
      } catch (err) {
        this._error = this._formatError(err);
        this._render();
      }
    });
  }
}

customElements.define("plant-care-panel", PlantCarePanel);
