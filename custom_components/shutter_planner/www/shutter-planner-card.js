/**
 * The Shutter Planner card: every shutter, where it is, where it should be and why.
 * It finds the entities of the integration by itself; there is nothing to list.
 */

const PLATFORM = "shutter_planner";
// As the integration: a shutter this close to its position is there.
const TOLERANCE = 3;

const TEXTS = {
  en: {
    title: "Shutters",
    description: "Every shutter: its position, the one wanted, and why.",
    off: "The shutters are not driven: this is only what would be done.",
    empty: "No shutter yet: add them in the settings of Shutter Planner.",
    none: "None of the shutters chosen for this card is planned.",
    hold: "Keep as is until everything closes",
    release: "Give back to the plan",
    release_all_confirm: "Give every shutter back to the plan?",
    until: "until",
    form_title: "Title",
    form_show_controls: "Show the controls of the house (administrators only)",
    form_covers: "Shutters (all of them if empty)",
  },
  fr: {
    title: "Volets",
    description: "Chaque volet : sa position, celle voulue, et pourquoi.",
    off: "Les volets ne sont pas pilotés : voici seulement ce qui serait fait.",
    empty: "Aucun volet : ajoutez-les dans les réglages de Shutter Planner.",
    none: "Aucun des volets choisis pour cette carte n'est planifié.",
    hold: "Garder tel quel jusqu'à la fermeture générale",
    release: "Rendre à l'automatisme",
    release_all_confirm: "Rendre tous les volets à l'automatisme ?",
    until: "jusqu'à",
    form_title: "Titre",
    form_show_controls: "Afficher les commandes de la maison (administrateurs seulement)",
    form_covers: "Volets (tous si vide)",
  },
};

const textsFor = (language) => TEXTS[(language || "en").split("-")[0]] || TEXTS.en;

const STYLE = `
  ha-card { padding: 16px; }
  .header, .row, .controls { display: flex; align-items: center; gap: 12px; }
  .header { min-height: 40px; }
  h2 { flex: 1; margin: 0; font-size: 1.4em; font-weight: 400; }
  .controls { flex-wrap: wrap; margin: 8px 0; color: var(--secondary-text-color); }
  .controls .space { flex: 1; }
  .note { margin: 8px 0; color: var(--secondary-text-color); }
  .note.off { color: var(--warning-color); }
  button, select { font: inherit; color: inherit; }
  button { background: none; border: 0; padding: 0; cursor: pointer; }
  button:focus-visible, select:focus-visible {
    outline: 2px solid var(--primary-color); outline-offset: 2px;
  }
  select {
    min-height: 36px; padding: 0 8px; border-radius: 8px;
    border: 1px solid var(--divider-color);
    background: var(--card-background-color); color: var(--primary-text-color);
  }
  .row { border-top: 1px solid var(--divider-color); }
  .shutter {
    flex: 1; min-width: 0; min-height: 52px; padding: 6px 0;
    display: flex; align-items: center; gap: 12px; text-align: start;
  }
  .shutter ha-icon { color: var(--state-icon-color); }
  .names { flex: 1; min-width: 0; }
  .name, .reason { display: block; overflow: hidden; text-overflow: ellipsis; }
  .name { white-space: nowrap; }
  .reason { font-size: 0.9em; color: var(--secondary-text-color); }
  .position { white-space: nowrap; }
  .wanted { color: var(--primary-color); font-weight: 500; }
  .icon {
    width: 40px; height: 40px; flex: none; border-radius: 50%;
    color: var(--secondary-text-color);
  }
  .icon.on { color: var(--primary-color); }
  .toggle {
    flex: none; width: 44px; height: 24px; border-radius: 12px; position: relative;
    background: var(--disabled-color, #bdbdbd); transition: background 0.2s;
  }
  .toggle::after {
    content: ""; position: absolute; top: 3px; left: 3px; width: 18px; height: 18px;
    border-radius: 50%; background: #fff; transition: transform 0.2s;
  }
  .toggle.on { background: var(--primary-color); }
  .toggle.on::after { transform: translateX(20px); }
`;

/** An element; its children are nodes or plain text, never HTML. */
function el(tag, attributes = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attributes)) {
    if (key === "onclick" || key === "onchange") node[key] = value;
    else if (value !== undefined && value !== null) node.setAttribute(key, value);
  }
  node.append(...children.filter((child) => child !== null && child !== undefined));
  return node;
}

const usable = (state) => state && !["unavailable", "unknown"].includes(state.state);

// Made on demand: HTMLElement must be read once Home Assistant has replaced it, see below.
const createCard = () => class extends HTMLElement {
  static getStubConfig() {
    return {};
  }

  static getConfigForm() {
    const texts = textsFor(document.documentElement.lang);
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "show_controls", default: true, selector: { boolean: {} } },
        { name: "covers", selector: { entity: { multiple: true, filter: { domain: "cover" } } } },
      ],
      computeLabel: (field) => texts[`form_${field.name}`],
    };
  }

  setConfig(config) {
    if (config.covers !== undefined && !Array.isArray(config.covers)) {
      throw new Error("covers must be a list of cover entities");
    }
    this._config = config;
    this._seen = undefined;
    this._update();
  }

  set hass(hass) {
    this._hass = hass;
    this._update();
  }

  getCardSize() {
    return 2 + (this._rows || 4);
  }

  getGridOptions() {
    return { columns: 12, min_columns: 6, rows: "auto" };
  }

  /** The integration's entities: those of the house, and those of each shutter. */
  _find() {
    const { entities, devices, states } = this._hass;
    const house = {};
    const shutters = new Map();
    for (const entry of Object.values(entities)) {
      if (entry.platform !== PLATFORM) continue;
      const { translation_key: key, device_id: device } = entry;
      const state = states[entry.entity_id];
      if (["target", "reason", "hold"].includes(key)) {
        if (!shutters.has(device)) shutters.set(device, { device });
        const shutter = shutters.get(device);
        shutter[key] = state;
        shutter.coverId ??= state?.attributes.cover;
      } else {
        house[key] = state;
      }
    }
    const chosen = this._config.covers?.length ? this._config.covers : null;
    const list = [...shutters.values()]
      .map((shutter) => ({
        ...shutter,
        name: devices[shutter.device]?.name_by_user || devices[shutter.device]?.name || "",
        cover: states[shutter.coverId],
      }))
      .filter((shutter) => !chosen || chosen.includes(shutter.coverId));
    // In the order chosen, else by name.
    list.sort((a, b) =>
      chosen
        ? chosen.indexOf(a.coverId) - chosen.indexOf(b.coverId)
        : a.name.localeCompare(b.name, this._hass.locale?.language),
    );
    return { house, list, planned: shutters.size };
  }

  _update() {
    if (!this._hass || !this._config) return;
    const found = this._find();
    // Home Assistant calls at every change in the house: draw only for one of ours.
    const seen = [
      this._hass.locale,
      this._hass.formatEntityState,
      this._hass.user?.is_admin,
      found.planned,
      ...Object.values(found.house),
      ...found.list.flatMap((s) => [s.name, s.cover, s.target, s.reason, s.hold]),
    ];
    if (this._seen?.length === seen.length && seen.every((v, i) => v === this._seen[i])) return;
    if (!this.shadowRoot) this.attachShadow({ mode: "open" });
    // A list being chosen from would close: draw once it is left.
    if (this.shadowRoot.activeElement?.tagName === "SELECT") return;
    this._seen = seen;
    this._rows = found.list.length;
    this._draw(found);
  }

  _draw({ house, list, planned }) {
    const focused = this.shadowRoot.activeElement?.dataset.key;
    const texts = textsFor(this._hass.locale?.language || this._hass.language);
    // The controls of the house are for administrators; the others keep the padlocks.
    const controls = this._config.show_controls !== false && this._hass.user?.is_admin === true;
    const card = el(
      "ha-card",
      {},
      el(
        "div",
        { class: "header" },
        el("h2", {}, this._config.title || texts.title),
        controls && house.drive ? this._drive(house.drive) : null,
      ),
    );
    if (house.drive?.state === "off") card.append(el("div", { class: "note off" }, texts.off));
    if (controls) card.append(this._controls(house, texts));
    if (!list.length) {
      card.append(el("div", { class: "note" }, planned ? texts.none : texts.empty));
    }
    card.append(...list.map((shutter) => this._row(shutter, texts)));
    this.shadowRoot.replaceChildren(el("style", {}, STYLE), card);
    if (focused) this.shadowRoot.querySelector(`[data-key="${focused}"]`)?.focus();
  }

  _label(state) {
    return this._hass.entities[state.entity_id]?.name || state.attributes.friendly_name;
  }

  _drive(state) {
    const on = state.state === "on";
    return el("button", {
      class: on ? "toggle on" : "toggle",
      role: "switch",
      "aria-checked": on,
      "aria-label": this._label(state),
      title: this._label(state),
      "data-key": state.entity_id,
      onclick: () => this._call("switch", on ? "turn_off" : "turn_on", state.entity_id),
    });
  }

  _controls({ season, season_choice: choice, forecast_max: forecast, release_all: release }, texts) {
    const line = el("div", { class: "controls" });
    if (choice) {
      const select = el(
        "select",
        {
          "aria-label": this._label(choice),
          title: this._label(choice),
          onchange: (event) => {
            const { value } = event.target;
            event.target.blur();
            this._call("select", "select_option", choice.entity_id, { option: value });
          },
        },
        ...(choice.attributes.options || []).map((option) => {
          const name = this._hass.formatEntityState(choice, option);
          // Automatic: say which season that is.
          const now = option === "auto" && choice.state === "auto" && usable(season);
          return el(
            "option",
            { value: option },
            now ? `${name} (${this._hass.formatEntityState(season)})` : name,
          );
        }),
      );
      select.value = choice.state;
      select.onblur = () => this._update();
      line.append(select);
    }
    if (usable(forecast)) {
      line.append(
        el("span", { title: this._label(forecast) }, `↑ ${this._hass.formatEntityState(forecast)}`),
      );
    }
    line.append(el("span", { class: "space" }));
    if (release) {
      line.append(
        this._icon("mdi:lock-open-variant", this._label(release), release.entity_id, () => {
          if (window.confirm(texts.release_all_confirm)) {
            this._call("button", "press", release.entity_id);
          }
        }),
      );
    }
    return line;
  }

  _row(shutter, texts) {
    const { cover, coverId, target, reason, hold, name } = shutter;
    const held = hold?.state === "on";
    let why = usable(reason) ? this._hass.formatEntityState(reason) : "";
    if (held && hold.attributes.until) {
      const until = this._hass.formatEntityAttributeValue(hold, "until");
      why = `${why || this._label(hold)} · ${texts.until} ${this._time(hold.attributes.until) || until}`;
    }
    return el(
      "div",
      { class: "row" },
      el(
        "button",
        {
          class: "shutter",
          "data-key": coverId || shutter.device,
          onclick: () => coverId && this._moreInfo(coverId),
        },
        el("ha-icon", { icon: this._coverIcon(cover) }),
        el(
          "span",
          { class: "names" },
          el("span", { class: "name" }, name),
          el("span", { class: "reason" }, why),
        ),
        this._position(cover, target),
      ),
      hold
        ? this._icon(
            held ? "mdi:lock" : "mdi:lock-open-outline",
            `${name} : ${held ? texts.release : texts.hold}`,
            hold.entity_id,
            () => this._call("switch", held ? "turn_off" : "turn_on", hold.entity_id),
            held,
          )
        : null,
    );
  }

  _position(cover, target) {
    const node = el("span", { class: "position" });
    if (!cover) return node;
    const current = cover.attributes.current_position;
    const known = usable(cover) && typeof current === "number";
    node.append(known ? this._percent(current) : this._hass.formatEntityState(cover));
    if (usable(target) && (!known || Math.abs(current - Number(target.state)) > TOLERANCE)) {
      node.append(" → ", el("span", { class: "wanted" }, this._percent(Number(target.state))));
    }
    return node;
  }

  _percent(value) {
    return new Intl.NumberFormat(this._hass.locale?.language, {
      style: "percent",
      maximumFractionDigits: 0,
    }).format(value / 100);
  }

  /** The hour, in the time zone and format the user chose; the day too if it is not today. */
  _time(value) {
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "";
    const { language, time_format: format, time_zone: zone } = this._hass.locale || {};
    const options = { timeZone: zone === "server" ? this._hass.config.time_zone : undefined };
    const day = (d) => d.toLocaleDateString("en", options);
    return date.toLocaleString(format === "system" ? undefined : language, {
      ...options,
      hour: "2-digit",
      minute: "2-digit",
      hour12: { 12: true, 24: false }[format],
      weekday: day(date) === day(new Date()) ? undefined : "short",
    });
  }

  _coverIcon(cover) {
    if (cover?.attributes.icon) return cover.attributes.icon;
    return cover?.state === "closed" ? "mdi:window-shutter" : "mdi:window-shutter-open";
  }

  _icon(icon, label, key, onclick, on = false) {
    return el(
      "button",
      { class: on ? "icon on" : "icon", "aria-label": label, title: label, "data-key": key, onclick },
      el("ha-icon", { icon }),
    );
  }

  _call(domain, service, entityId, data = {}) {
    // Home Assistant tells the user of a failure by itself.
    this._hass.callService(domain, service, data, { entity_id: entityId }).catch(() => {});
  }

  _moreInfo(entityId) {
    this.dispatchEvent(
      new CustomEvent("hass-more-info", { detail: { entityId }, bubbles: true, composed: true }),
    );
  }
};

// This file runs before Home Assistant's own, which replaces window.customElements and
// HTMLElement: a card defined at once would be forgotten. Its first element says it is done.
customElements.whenDefined("home-assistant").then(() => {
  if (!window.customElements.get("shutter-planner-card")) {
    window.customElements.define("shutter-planner-card", createCard());
  }
});

window.customCards = window.customCards || [];
if (!window.customCards.some((card) => card.type === "shutter-planner-card")) {
  const texts = textsFor(document.documentElement.lang || navigator.language);
  window.customCards.push({
    type: "shutter-planner-card",
    name: "Shutter Planner",
    description: texts.description,
    preview: true,
    documentationURL: "https://github.com/Aarklendoia/ha-shutter-planner#card",
  });
}
