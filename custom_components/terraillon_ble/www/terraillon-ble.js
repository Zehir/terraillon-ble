/* Terraillon BLE: dashboard card and page to assign, correct and delete weighings. */

const TEXTS = {
  en: {
    title: "Weighings",
    toAssign: "To assign",
    whose: "Who is it?",
    history: "History",
    all: "All",
    remove: "Delete",
    confirm: "Delete?",
    more: "Show more",
    empty: "No weighing yet: step on the scale.",
    noPeople: "Add people to assign the weighings.",
    managePeople: "Manage people",
    back: "Back",
    failed: "Failed: ",
  },
  fr: {
    title: "Pesées",
    toAssign: "À attribuer",
    whose: "C'est qui ?",
    history: "Historique",
    all: "Toutes",
    remove: "Supprimer",
    confirm: "Supprimer ?",
    more: "Voir plus",
    empty: "Aucune pesée pour l'instant : montez sur la balance.",
    noPeople: "Ajoutez des personnes pour attribuer les pesées.",
    managePeople: "Gérer les personnes",
    back: "Retour",
    failed: "Échec : ",
  },
};

const PAGE_SIZE = 10;
const CONFIRM_DELAY = 4000; // ms
const OPTIONS_PAGE = "/config/integrations/integration/terraillon_ble";
const TRASH =
  "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z";
const ARROW = "M20,11V13H8L13.5,18.5L12.08,19.92L4.16,12L12.08,4.08L13.5,5.5L8,11H20Z";

const STYLE = `
  :host { display: block; color: var(--primary-text-color); }
  ha-card {
    display: block; padding: 16px; box-sizing: border-box;
    background: var(--ha-card-background, var(--card-background-color, #fff));
    border-radius: var(--ha-card-border-radius, 12px);
    border: var(--ha-card-border-width, 1px) solid
      var(--ha-card-border-color, var(--divider-color, #e0e0e0));
  }
  ha-card + ha-card { margin-top: 16px; }
  h2 { margin: 0 0 12px; font-size: 1.3em; font-weight: 500; }
  h3 { margin: 20px 0 8px; font-size: 1em; font-weight: 500; }
  h2 + h3, h3:first-child { margin-top: 0; }
  p { margin: 8px 0; color: var(--secondary-text-color); }
  button, select {
    font: inherit; color: inherit; cursor: pointer; min-height: 40px;
    border: 1px solid var(--divider-color, #ccc); border-radius: 10px;
    background: transparent; padding: 4px 12px;
  }
  button:focus-visible, select:focus-visible {
    outline: 2px solid var(--primary-color); outline-offset: 1px;
  }
  button:disabled, select:disabled { opacity: .5; cursor: default; }
  select option { color: var(--primary-text-color); background: var(--card-background-color, #fff); }
  svg { width: 20px; height: 20px; fill: currentColor; display: block; }
  .pending {
    border-radius: 12px; padding: 12px; margin-bottom: 8px;
    border: 1px solid var(--warning-color, #ffa600);
  }
  .line { display: flex; align-items: center; gap: 12px; }
  .grow { flex: 1; min-width: 0; }
  .weight { font-weight: 500; white-space: nowrap; font-variant-numeric: tabular-nums; }
  .pending .weight { font-size: 1.7em; line-height: 1.2; }
  .date { color: var(--secondary-text-color); font-size: .9em; }
  .people { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 10px; }
  .people button {
    flex: 1 1 110px; padding: 8px 12px; border-color: var(--primary-color);
    overflow-wrap: anywhere;
  }
  .people small { display: block; color: var(--secondary-text-color); }
  .chips { display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 4px; }
  .chips button { border-radius: 20px; }
  .chips button[aria-pressed="true"] {
    background: var(--primary-color); border-color: var(--primary-color);
    color: var(--text-primary-color, #fff);
  }
  .row { padding: 8px 0; border-bottom: 1px solid var(--divider-color, #e0e0e0); }
  .row select { width: 38%; max-width: 180px; text-overflow: ellipsis; }
  .delete { border-color: transparent; padding: 4px 9px; color: var(--secondary-text-color); }
  .delete.sure { color: var(--error-color, #db4437); border-color: currentColor; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  .error { color: var(--error-color, #db4437); }
`;

/** Text always goes through textContent: names come from the user. */
function el(tag, props = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props)) {
    if (key.startsWith("aria-")) node.setAttribute(key, value);
    else node[key] = value;
  }
  node.append(...children.filter((child) => child != null));
  return node;
}

function icon(path) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const shape = document.createElementNS(ns, "path");
  shape.setAttribute("d", path);
  svg.append(shape);
  return svg;
}

function navigate(path) {
  history.pushState(null, "", path);
  window.dispatchEvent(new CustomEvent("location-changed", { detail: { replace: false } }));
}

class TerraillonBleCard extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: "open" });
    this._config = {};
    this._scales = null;
    this._filters = {}; // scale -> person id, or null for everyone
    this._shown = {}; // scale -> number of rows
    this._confirming = null;
    this._busy = false;
    this._error = null;
  }

  static getStubConfig() {
    return {};
  }

  setConfig(config) {
    this._config = config || {};
    this._render();
  }

  getCardSize() {
    return 6;
  }

  set hass(hass) {
    const previous = this._hass;
    this._hass = hass;
    if (!previous || previous.connection !== hass.connection) this._subscribe();
    if (!previous || previous.locale !== hass.locale) this._render();
  }

  connectedCallback() {
    this._subscribe();
  }

  disconnectedCallback() {
    this._unsubscribe();
    clearTimeout(this._timer);
    this._confirming = null;
  }

  _unsubscribe() {
    const subscription = this._subscription;
    this._subscription = null;
    if (subscription) subscription.then((unsub) => unsub()).catch(() => {});
  }

  _subscribe() {
    if (!this._hass || !this.isConnected) return;
    this._unsubscribe();
    const subscription = this._hass.connection.subscribeMessage(
      (message) => {
        this._scales = message.scales;
        this._render();
      },
      { type: "terraillon_ble/subscribe" }
    );
    this._subscription = subscription;
    subscription.catch((err) => {
      if (this._subscription !== subscription) return;
      this._subscription = null;
      this._fail(err);
    });
  }

  _fail(err) {
    this._error = this._text("failed") + (err && err.message ? err.message : String(err));
    this._render();
  }

  async _call(service, data) {
    if (this._busy) return;
    this._busy = true;
    this._error = null;
    this._render();
    try {
      await this._hass.callService("terraillon_ble", service, data);
      this._busy = false;
      this._render();
    } catch (err) {
      this._busy = false;
      this._fail(err);
    }
  }

  _assign(weighing, person) {
    const data = { weighing_id: weighing.id };
    if (person) data.person = person.name;
    this._call("assign_weighing", data);
  }

  _delete(weighing) {
    clearTimeout(this._timer);
    if (this._confirming === weighing.id) {
      this._confirming = null;
      this._call("delete_weighing", { weighing_id: weighing.id });
      return;
    }
    this._confirming = weighing.id;
    this._timer = setTimeout(() => {
      this._confirming = null;
      this._render();
    }, CONFIRM_DELAY);
    this._render();
  }

  // Formatting

  get _language() {
    return this._hass?.locale?.language || this._hass?.language || "en";
  }

  _text(key) {
    return (TEXTS[this._language.split("-")[0]] || TEXTS.en)[key];
  }

  _weight(weight) {
    const number = new Intl.NumberFormat(this._language, {
      minimumFractionDigits: 1,
      maximumFractionDigits: 1,
    });
    return `${number.format(weight)} kg`;
  }

  _date(timestamp) {
    const locale = this._hass?.locale || {};
    const options = {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    };
    if (locale.time_zone === "server") options.timeZone = this._hass.config.time_zone;
    if (locale.time_format === "12") options.hour12 = true;
    if (locale.time_format === "24") options.hourCycle = "h23";
    const date = new Date(timestamp);
    if (date.getFullYear() !== new Date().getFullYear()) options.year = "numeric";
    return new Intl.DateTimeFormat(this._language, options).format(date);
  }

  /** Weight of this person around that time, to help recognize them. */
  _usual(scale, person, weighing) {
    const when = Date.parse(weighing.timestamp);
    let best = null;
    for (const other of scale.weighings) {
      if (other.person_id !== person.id) continue;
      const gap = Math.abs(Date.parse(other.timestamp) - when);
      if (!best || gap < best.gap) best = { gap, weight: other.weight };
    }
    return best ? best.weight : person.approximate_weight;
  }

  // Rendering

  _render() {
    if (!this._hass) return;
    // Keep the keyboard focus on the same control.
    const focused = this.shadowRoot.activeElement?.dataset.key;
    const scales = (this._scales || []).filter(
      (scale) => !this._config.entry_id || scale.entry_id === this._config.entry_id
    );
    const cards = scales.map((scale) => this._scale(scale, scales.length > 1));
    if (!cards.length) {
      cards.push(el("ha-card", {}, this._scales ? el("p", { textContent: this._text("empty") }) : null));
    }
    if (this._error) {
      cards[0].prepend(el("p", { className: "error", role: "alert", textContent: this._error }));
    }
    this.shadowRoot.replaceChildren(el("style", { textContent: STYLE }), ...cards);
    if (focused) {
      [...this.shadowRoot.querySelectorAll("[data-key]")]
        .find((node) => node.dataset.key === focused)
        ?.focus({ preventScroll: true });
    }
  }

  _control(tag, key, props, ...children) {
    const node = el(tag, { disabled: this._busy, ...props }, ...children);
    node.dataset.key = key;
    return node;
  }

  _scale(scale, several) {
    const card = el("ha-card");
    const title = this._config.title ?? (this._config.page && !several ? "" : this._text("title"));
    if (several || title) {
      card.append(el("h2", { textContent: several ? scale.title : title }));
    }
    if (!scale.people.length) {
      card.append(el("p", { textContent: this._text("noPeople") }));
    }

    const pending = scale.people.length ? scale.weighings.filter((w) => !w.person_id) : [];
    if (pending.length) {
      card.append(el("h3", { textContent: `${this._text("toAssign")} (${pending.length})` }));
      const shown = this._shown[`${scale.entry_id}-pending`] || PAGE_SIZE;
      card.append(...pending.slice(0, shown).map((w) => this._pending(scale, w)));
      if (pending.length > shown) card.append(this._more(`${scale.entry_id}-pending`, shown));
    }

    if (!scale.weighings.length) {
      card.append(el("p", { textContent: this._text("empty") }));
    } else {
      card.append(el("h3", { textContent: this._text("history") }));
      this._history(card, scale);
    }

    if (this._hass.user?.is_admin) {
      card.append(
        el("div", { className: "actions" },
          this._control("button", `people-${scale.entry_id}`, {
            textContent: this._text("managePeople"),
            onclick: () => navigate(OPTIONS_PAGE),
          })
        )
      );
    }
    return card;
  }

  _pending(scale, weighing) {
    const buttons = scale.people.map((person) => {
      const usual = this._usual(scale, person, weighing);
      return this._control(
        "button",
        `assign-${weighing.id}-${person.id}`,
        { onclick: () => this._assign(weighing, person) },
        person.name,
        usual == null ? null : el("small", { textContent: `~ ${this._weight(usual)}` })
      );
    });
    return el("div", { className: "pending" },
      el("div", { className: "line" },
        el("div", { className: "grow" },
          el("div", { className: "weight", textContent: this._weight(weighing.weight) }),
          el("div", { className: "date", textContent: this._date(weighing.timestamp) })
        ),
        this._deleteButton(weighing, "pending")
      ),
      el("div", { className: "people", role: "group", "aria-label": this._text("whose") }, ...buttons)
    );
  }

  _history(card, scale) {
    let filter = this._filters[scale.entry_id] ?? null;
    if (!scale.people.some((person) => person.id === filter)) filter = null;
    if (scale.people.length > 1) {
      const chips = [{ id: null, name: this._text("all") }, ...scale.people].map((person) =>
        this._control("button", `filter-${scale.entry_id}-${person.id}`, {
          textContent: person.name,
          "aria-pressed": String(person.id === filter),
          onclick: () => {
            this._filters[scale.entry_id] = person.id;
            delete this._shown[scale.entry_id];
            this._render();
          },
        })
      );
      card.append(el("div", { className: "chips" }, ...chips));
    }

    const rows = scale.weighings.filter((w) => filter === null || w.person_id === filter);
    const shown = this._shown[scale.entry_id] || PAGE_SIZE;
    for (const weighing of rows.slice(0, shown)) {
      let person = null;
      if (scale.people.length) {
        person = this._control("select", `person-${weighing.id}`, {
          "aria-label": `${this._text("whose")} ${this._weight(weighing.weight)}`,
          onchange: (event) =>
            this._assign(weighing, scale.people.find((p) => p.id === event.target.value)),
        });
        person.append(
          el("option", { value: "", textContent: this._text("toAssign") }),
          ...scale.people.map((p) => el("option", { value: p.id, textContent: p.name }))
        );
        person.value = weighing.person_id || "";
      }
      card.append(
        el("div", { className: "row line" },
          el("div", { className: "grow" },
            el("div", { className: "weight", textContent: this._weight(weighing.weight) }),
            el("div", { className: "date", textContent: this._date(weighing.timestamp) })
          ),
          person,
          this._deleteButton(weighing, "row")
        )
      );
    }
    if (rows.length > shown) card.append(this._more(scale.entry_id, shown));
  }

  _more(key, shown) {
    return el("div", { className: "actions" },
      this._control("button", `more-${key}`, {
        textContent: this._text("more"),
        onclick: () => {
          this._shown[key] = shown + PAGE_SIZE;
          this._render();
        },
      })
    );
  }

  _deleteButton(weighing, place) {
    const sure = this._confirming === weighing.id;
    return this._control(
      "button",
      `delete-${place}-${weighing.id}`,
      {
        className: sure ? "delete sure" : "delete",
        title: this._text("remove"),
        "aria-label": `${this._text("remove")} ${this._weight(weighing.weight)}`,
        onclick: () => this._delete(weighing),
      },
      sure ? this._text("confirm") : icon(TRASH)
    );
  }
}

/** Page opened from the device. */
class TerraillonBlePanel extends HTMLElement {
  constructor() {
    super();
    const root = this.attachShadow({ mode: "open" });
    this._title = el("h1");
    this._back = el("button", {
      onclick: () => (history.length > 1 ? history.back() : navigate("/")),
    }, icon(ARROW));
    this._card = document.createElement("terraillon-ble-card");
    this._card.setConfig({ page: true });
    root.append(
      el("style", {
        textContent: `
          :host {
            display: block; min-height: 100%; box-sizing: border-box;
            background: var(--primary-background-color); color: var(--primary-text-color);
          }
          header {
            display: flex; align-items: center; gap: 8px; padding: 0 8px;
            height: var(--header-height, 56px); position: sticky; top: 0; z-index: 1;
            background: var(--app-header-background-color, var(--primary-color));
            color: var(--app-header-text-color, #fff);
          }
          h1 { font-size: 20px; font-weight: 400; margin: 0; }
          button {
            border: 0; background: none; color: inherit; cursor: pointer; padding: 12px;
          }
          svg { width: 24px; height: 24px; fill: currentColor; display: block; }
          main { max-width: 600px; margin: 0 auto; padding: 16px; box-sizing: border-box; }
        `,
      }),
      el("header", {}, this._back, this._title),
      el("main", {}, this._card)
    );
  }

  set hass(hass) {
    this._card.hass = hass;
    this._title.textContent = this._card._text("title");
    this._back.setAttribute("aria-label", this._card._text("back"));
  }
}

if (!customElements.get("terraillon-ble-card")) {
  customElements.define("terraillon-ble-card", TerraillonBleCard);
  customElements.define("terraillon-ble-panel", TerraillonBlePanel);
  window.customCards = window.customCards || [];
  window.customCards.push({
    type: "terraillon-ble-card",
    name: "Terraillon BLE",
    description: "Assign, correct and delete weighings / Attribuer, corriger et supprimer des pesées",
    documentationURL: "https://github.com/Zehir/terraillon-ble#people",
  });
}
