/* Terraillon BLE: dashboard card and page to assign, correct and delete weighings. */

const TEXTS = {
  en: {
    title: "Weighings",
    toAssign: "To assign",
    whose: "Who is it?",
    assignedTo: "Assigned to",
    previous: "Previous",
    next: "Next",
    chart: "Weight over time",
    showChart: "Show the graph",
    period: "Period",
    days30: "30 days",
    days90: "90 days",
    year: "1 year",
    noPoints: "No weighing to show: choose another period or show someone.",
    ever: "All",
    remove: "Delete",
    confirm: "Delete?",
    more: "Show more",
    empty: "No weighing yet: step on the data.",
    noPeople: "Add people to assign the weighings.",
    settings: "Settings",
    people: "People",
    add: "Add a person",
    edit: "Edit",
    name: "Name",
    color: "Color",
    approximate: "Approximate weight (kg)",
    approximateHelp: "Used to recognize this person until their first weighing.",
    save: "Save",
    cancel: "Cancel",
    removePerson: "Remove this person",
    keepWeighings: "Remove, keep the weighings to assign",
    dropWeighings: "Remove with the weighings",
    removeQuestion: "What about their weighings?",
    weighing: "weighing",
    weighings: "weighings",
    showWeight: "Show each person's weight on the buttons to assign",
    cardTitle: "Title",
    tolerance: "Tolerance (kg)",
    toleranceHelp:
      "A weighing is assigned on its own when a single person's weight is within this distance.",
    name_required: "Enter a name.",
    name_exists: "This name is already used.",
    badWeight: "Enter a weight between 1 and 300 kg, or nothing.",
    badTolerance: "Enter a value between 0.1 and 50 kg.",
    back: "Back",
    failed: "Failed: ",
  },
  fr: {
    title: "Pesées",
    toAssign: "À attribuer",
    whose: "C'est qui ?",
    assignedTo: "Attribuée à",
    previous: "Précédente",
    next: "Suivante",
    chart: "Évolution du poids",
    showChart: "Afficher le graphique",
    period: "Période",
    days30: "30 jours",
    days90: "90 jours",
    year: "1 an",
    noPoints: "Aucune pesée à afficher : changez de période ou affichez quelqu'un.",
    ever: "Tout",
    remove: "Supprimer",
    confirm: "Supprimer ?",
    more: "Voir plus",
    empty: "Aucune pesée pour l'instant : montez sur la balance.",
    noPeople: "Ajoutez des personnes pour attribuer les pesées.",
    settings: "Réglages",
    people: "Personnes",
    add: "Ajouter une personne",
    edit: "Modifier",
    name: "Nom",
    color: "Couleur",
    approximate: "Poids approximatif (kg)",
    approximateHelp: "Sert à reconnaître cette personne jusqu'à sa première pesée.",
    save: "Enregistrer",
    cancel: "Annuler",
    removePerson: "Supprimer cette personne",
    keepWeighings: "Supprimer, garder les pesées à attribuer",
    dropWeighings: "Supprimer avec les pesées",
    removeQuestion: "Que faire de ses pesées ?",
    weighing: "pesée",
    weighings: "pesées",
    showWeight: "Afficher le poids de chaque personne sur les boutons d'attribution",
    cardTitle: "Titre",
    tolerance: "Tolérance (kg)",
    toleranceHelp:
      "Une pesée est attribuée automatiquement quand le poids d'une seule personne est à moins de cet écart.",
    name_required: "Saisissez un nom.",
    name_exists: "Ce nom est déjà utilisé.",
    badWeight: "Saisissez un poids entre 1 et 300 kg, ou rien.",
    badTolerance: "Saisissez une valeur entre 0,1 et 50 kg.",
    back: "Retour",
    failed: "Échec : ",
  },
};

const PAGE_SIZE = 10;
const HIDDEN_KEY = "terraillon-ble-hidden";
const WIDE = 560; // px: from this width, the details are beside the graphs
const DETAILS = 220; // px, width of the details
const GAP = 24; // px
const DAY = 86400; // s
const PERIODS = { days30: 30 * DAY, days90: 90 * DAY, year: 365 * DAY, ever: Infinity };
const CONFIRM_DELAY = 4000; // ms
const PAGE = "/terraillon-ble";
const TRASH =
  "M19,4H15.5L14.5,3H9.5L8.5,4H5V6H19M6,19A2,2 0 0,0 8,21H16A2,2 0 0,0 18,19V7H6V19Z";
const PREVIOUS = "M15.41,16.58L10.83,12L15.41,7.41L14,6L8,12L14,18L15.41,16.58Z";
const NEXT = "M8.59,16.58L13.17,12L8.59,7.41L10,6L16,12L10,18L8.59,16.58Z";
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
  .chips { margin-top: 12px; }
  .chips button { border-radius: 20px; display: flex; align-items: center; gap: 8px; }
  .chips small { color: var(--secondary-text-color); }
  .chips button[aria-pressed="false"] { border-style: dashed; color: var(--secondary-text-color); }
  .chips button[aria-pressed="false"] .swatch { background: none; }
  .swatch {
    display: inline-block; width: 8px; height: 8px; border-radius: 50%; flex: none;
    background: var(--person); border: 2px solid var(--person);
  }
  .tip .swatch { margin-right: 6px; }
  input[type="color"] { width: 64px; padding: 4px; cursor: pointer; }
  .row { padding: 8px 0; border-bottom: 1px solid var(--divider-color, #e0e0e0); }
  .view { display: grid; gap: 12px; margin-top: 12px; }
  .view.wide { grid-template-columns: minmax(0, 1fr) ${DETAILS}px; gap: ${GAP}px; align-items: start; }
  .wide .details { order: 1; }
  .details {
    position: sticky; top: calc(var(--header-height, 56px) + 8px); z-index: 1; padding: 12px;
    border: 2px solid var(--person); border-radius: 12px;
    background: var(--card-background-color, #fff);
  }
  .details .weight { font-size: 1.7em; line-height: 1.2; }
  .details label { margin: 10px 0; }
  .details select { display: block; width: 100%; margin-top: 4px; text-overflow: ellipsis; }
  .details .steps { display: flex; gap: 8px; }
  .details .steps button { flex: 1; display: flex; align-items: center; justify-content: center; }
  .narrow .details label { display: flex; align-items: center; gap: 12px; white-space: nowrap; }
  .narrow .details select { margin: 0; flex: 1; min-width: 0; }
  .delete { border-color: transparent; padding: 4px 9px; color: var(--secondary-text-color); }
  .delete.sure { color: var(--error-color, #db4437); border-color: currentColor; }
  .chart { position: relative; margin-bottom: 12px; }
  .chart svg {
    width: 100%; height: auto; fill: none; touch-action: manipulation; cursor: pointer; border-radius: 8px;
    font-size: 12px; font-variant-numeric: tabular-nums;
  }
  .chart svg:focus-visible { outline: 2px solid var(--primary-color); }
  .chart text { fill: var(--secondary-text-color); }
  .grid { stroke: var(--divider-color, #e0e0e0); }
  .curve, .dots, .ring { stroke: var(--person); stroke-linecap: round; stroke-linejoin: round; }
  .curve { stroke-width: 2; }
  .ring { stroke: var(--ha-card-background, var(--card-background-color, #fff)); }
  .cross { stroke: var(--secondary-text-color); }
  .tip {
    position: absolute; top: 0; pointer-events: none; white-space: nowrap; padding: 6px 10px;
    border-radius: 8px; border: 1px solid var(--divider-color, #ccc); font-size: .9em;
    background: var(--card-background-color, #fff); box-shadow: 0 2px 6px rgba(0, 0, 0, .2);
  }
  .tip strong { display: block; font-weight: 500; font-size: 1.1em; }
  .heading { display: flex; align-items: center; justify-content: space-between; gap: 12px; margin-top: 16px; }
  .heading h3 { margin: 0; }
  .actions { display: flex; flex-wrap: wrap; gap: 8px; margin-top: 12px; }
  form { border: 1px solid var(--divider-color, #ccc); border-radius: 12px; padding: 12px; margin: 8px 0; }
  label { display: block; margin-bottom: 10px; }
  label small { display: block; color: var(--secondary-text-color); margin-top: 4px; }
  input {
    font: inherit; color: inherit; background: transparent; display: block; width: 100%;
    box-sizing: border-box; min-height: 40px; padding: 4px 12px; margin-top: 4px;
    border: 1px solid var(--divider-color, #ccc); border-radius: 10px;
  }
  input:focus-visible { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  label.check { display: flex; align-items: center; gap: 12px; min-height: 40px; cursor: pointer; }
  .check input { width: 20px; height: 20px; min-height: 0; margin: 0; flex: none; accent-color: var(--primary-color); }
  .name { font-weight: 500; overflow-wrap: anywhere; }
  .main {
    background: var(--primary-color); border-color: var(--primary-color);
    color: var(--text-primary-color, #fff);
  }
  .danger { color: var(--error-color, #db4437); border-color: currentColor; }
  .error {
    color: var(--error-color, #db4437); position: sticky; top: 64px; z-index: 1;
    background: var(--card-background-color, #fff); padding: 8px 0; margin: 0;
  }
`;

const color = (person) => person?.color || "var(--primary-color)";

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

function shape(tag, attributes = {}, ...children) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [key, value] of Object.entries(attributes)) node.setAttribute(key, value);
  node.append(...children);
  return node;
}

function icon(path) {
  return shape("svg", { viewBox: "0 0 24 24", "aria-hidden": "true" }, shape("path", { d: path }));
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
    this._data = null;
    this._hidden = new Set(); // ids of the people not shown
    try {
      this._hidden = new Set(JSON.parse(localStorage.getItem(HIDDEN_KEY)) || []);
    } catch (err) {
      // No storage, or unreadable: everyone is shown.
    }
    this._shown = 0; // number of weighings to assign listed, 0 for the default
    this._period = "days90";
    this._selected = null; // weighing shown in detail
    this._width = 0; // of the card, the graphs are drawn to fit
    this._confirming = null;
    this._busy = false;
    this._error = null;
    this._form = null; // person being added or edited, with what was typed
    this._settingsDraft = null; // settings being changed
  }

  static getStubConfig() {
    return { show_chart: true, show_person_weight: true };
  }

  /** Visual editor of the card. */
  static getConfigForm() {
    const texts = TEXTS[(document.documentElement.lang || "en").split("-")[0]] || TEXTS.en;
    const labels = {
      title: texts.cardTitle,
      show_chart: texts.showChart,
      show_person_weight: texts.showWeight,
    };
    return {
      schema: [
        { name: "title", selector: { text: {} } },
        { name: "show_chart", selector: { boolean: {} } },
        { name: "show_person_weight", selector: { boolean: {} } },
      ],
      computeLabel: (schema) => labels[schema.name],
    };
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
    this._resize = new ResizeObserver(([entry]) => {
      const width = Math.round(entry.contentRect.width);
      if (!width || width === this._width) return;
      this._width = width;
      // Outside of the callback: drawing changes the height being observed.
      requestAnimationFrame(() => this._render());
    });
    this._resize.observe(this);
  }

  disconnectedCallback() {
    this._resize.disconnect();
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
        this._data = this._read(message);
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

  /** Weighings come in short, see frontend.py. */
  _read(message) {
    const read = (points, person_id) =>
      points.map(([time, weight, id, scale]) => ({
        id, time, weight, person_id, scale: message.scales[scale],
      }));
    return {
      ...message,
      several_scales: message.scales.length > 1,
      unassigned: read(message.unassigned, null).reverse(), // newest first
      people: message.people.map((person) => ({
        ...person,
        weighings: read(person.points, person.id),
      })),
    };
  }

  get _wide() {
    return this._width >= WIDE;
  }

  _fail(err) {
    const known = err && ["name_required", "name_exists", "badWeight", "badTolerance"].includes(err.code);
    this._error = known
      ? this._text(err.code)
      : this._text("failed") + (err && err.message ? err.message : String(err));
    this._render();
  }

  _call(service, data) {
    return this._run(() => this._hass.callService("terraillon_ble", service, data));
  }

  /** Change a setting; `done` clears what was typed. */
  _set(command, data, done) {
    return this._run(async () => {
      await this._hass.callWS({ type: `terraillon_ble/${command}`, ...data });
      done();
    });
  }

  async _run(action) {
    if (this._busy) return;
    this._busy = true;
    this._error = null;
    this._render();
    try {
      await action();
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
      if (weighing.person_id) this._selected = weighing; // then the closest one is shown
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
    const options = {
      weekday: "short",
      day: "numeric",
      month: "short",
      hour: "2-digit",
      minute: "2-digit",
    };
    if (new Date(timestamp).getFullYear() !== new Date().getFullYear()) options.year = "numeric";
    return this._format(timestamp, options);
  }

  /** With the time zone and clock chosen by the user. */
  _format(timestamp, options) {
    const locale = this._hass?.locale || {};
    const choices = { ...options };
    if (locale.time_zone === "server") choices.timeZone = this._hass.config.time_zone;
    if (options.hour && locale.time_format === "12") choices.hour12 = true;
    if (options.hour && locale.time_format === "24") choices.hourCycle = "h23";
    return new Intl.DateTimeFormat(this._language, choices).format(new Date(timestamp));
  }

  /** When, and on which scale if there are several. */
  _details(data, weighing) {
    const date = this._date(weighing.time * 1000);
    return data.several_scales && weighing.scale ? `${date} · ${weighing.scale}` : date;
  }

  /** Weight of this person around that time, to help recognize them. */
  _usual(person, weighing) {
    const when = weighing.time;
    let best = null;
    for (const { time, weight } of person.weighings) {
      const gap = Math.abs(time - when);
      if (!best || gap < best.gap) best = { gap, weight };
    }
    return best ? best.weight : person.approximate_weight;
  }

  // Rendering

  _render() {
    if (!this._hass) return;
    // Keep the keyboard focus on the same control.
    const focused = this.shadowRoot.activeElement?.dataset.key;
    const data = this._data;
    const cards = data ? [this._weighings(data)] : [el("ha-card")];
    if (data && this._config.page && this._hass.user?.is_admin) {
      // Without anyone, start with adding people.
      cards.splice(data.people.length ? 1 : 0, 0, this._settings(data));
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

  _weighings(data) {
    const card = el("ha-card");
    const title = this._config.title ?? (this._config.page ? "" : this._text("title"));
    if (title) card.append(el("h2", { textContent: title }));
    if (!data.people.length) {
      card.append(el("p", { textContent: this._text("noPeople") }));
    }

    const pending = data.unassigned;
    if (pending.length) {
      card.append(el("h3", { textContent: `${this._text("toAssign")} (${pending.length})` }));
      const shown = this._shown || PAGE_SIZE;
      card.append(...pending.slice(0, shown).map((w) => this._pending(data, w)));
      if (pending.length > shown) card.append(this._more(shown));
    }

    if (data.people.some((person) => person.weighings.length)) this._view(card, data);
    else if (!pending.length) card.append(el("p", { textContent: this._text("empty") }));

    if (this._hass.user?.is_admin && !this._config.page) {
      card.append(
        el("div", { className: "actions" },
          this._control("button", "settings", {
            textContent: this._text("settings"),
            onclick: () => navigate(PAGE),
          })
        )
      );
    }
    return card;
  }

  // Settings, on the page only

  /** Number typed with a dot or a comma: null when empty, NaN when invalid. */
  _number(text, min, max) {
    const clean = String(text).trim().replace(",", ".");
    if (!clean) return null;
    const value = Number(clean);
    return value >= min && value <= max ? value : NaN;
  }

  _typed(number) {
    return number == null
      ? ""
      : new Intl.NumberFormat(this._language, { useGrouping: false }).format(number);
  }

  _settings(data) {
    const card = el("ha-card");
    card.append(el("h3", { textContent: this._text("people") }));
    const form = this._form;
    for (const person of data.people) {
      card.append(
        form?.person_id === person.id ? this._personForm(form, person) : this._person(data, person)
      );
    }
    if (form && !form.person_id) {
      card.append(this._personForm(form, null));
    } else {
      card.append(
        el("div", { className: "actions" },
          this._control("button", "add", {
            textContent: this._text("add"),
            onclick: () => this._open({ name: "", weight: "" }),
          })
        )
      );
    }
    card.append(el("h3", { textContent: this._text("settings") }), this._settingsForm(data));
    return card;
  }

  _open(form) {
    this._form = form;
    this._error = null;
    this._render();
    const key = form && `name-${form.person_id}`;
    [...this.shadowRoot.querySelectorAll("input")].find((i) => i.dataset.key === key)?.focus();
  }

  _person(data, person) {
    const details = [`${person.weighings.length} ${this._text(person.weighings.length < 2 ? "weighing" : "weighings")}`];
    const usual = this._usual(person, { time: Date.now() / 1000 });
    if (usual != null) details.unshift(`~ ${this._weight(usual)}`);
    return el("div", { className: "row line" },
      el("div", { className: "grow" },
        el("div", { className: "name" }, this._swatch(person), ` ${person.name}`),
        el("div", { className: "date", textContent: details.join(" · ") })
      ),
      this._control("button", `edit-${person.id}`, {
        textContent: this._text("edit"),
        "aria-label": `${this._text("edit")} ${person.name}`,
        onclick: () =>
          this._open({
            person_id: person.id,
            name: person.name,
            weight: this._typed(person.approximate_weight),
            color: person.color,
          }),
      })
    );
  }

  _field(key, label, help, value, oninput, props = {}) {
    return el("label", {},
      this._text(label),
      this._control("input", key, {
        value,
        autocomplete: "off",
        oninput: (event) => oninput(event.target.value),
        ...props,
      }),
      help ? el("small", { textContent: this._text(help) }) : null
    );
  }

  _personForm(form, person) {
    const close = () => {
      this._form = null;
    };
    const target = person ? { person_id: person.id } : {};
    const node = el("form", {
      onsubmit: (event) => {
        event.preventDefault();
        const weight = this._number(form.weight, 1, 300);
        if (Number.isNaN(weight)) this._fail({ code: "badWeight" });
        else {
          this._set(
            "save_person",
            {
              ...target,
              name: form.name,
              approximate_weight: weight,
              ...(form.color ? { color: form.color } : {}),
            },
            close
          );
        }
      },
    });
    if (form.removing) {
      const remove = (key, delete_weighings) =>
        this._control("button", `${key}-${person.id}`, {
          type: "button",
          className: "danger",
          textContent: this._text(key),
          onclick: () => this._set("remove_person", { ...target, delete_weighings }, close),
        });
      node.append(
        el("div", { className: "name", textContent: person.name }),
        person.weighings.length ? el("p", { textContent: this._text("removeQuestion") }) : "",
        el("div", { className: "actions" },
          ...(person.weighings.length
            ? [remove("keepWeighings", false), remove("dropWeighings", true)]
            : [remove("removePerson", false)]),
          this._cancel(person.id)
        )
      );
      return node;
    }
    node.append(
      this._field(`name-${form.person_id}`, "name", null, form.name, (value) => {
        form.name = value;
      }),
      this._field(
        `weight-${form.person_id}`, "approximate", "approximateHelp", form.weight,
        (value) => {
          form.weight = value;
        },
        { inputMode: "decimal" }
      ),
      // Someone new gets a color on their own, to change afterwards.
      person
        ? this._field(`color-${form.person_id}`, "color", null, form.color, (value) => {
            form.color = value;
          }, { type: "color" })
        : "",
      el("div", { className: "actions" },
        this._control("button", `save-${form.person_id}`, {
          className: "main",
          type: "submit",
          textContent: this._text("save"),
        }),
        this._cancel(form.person_id),
        person &&
          this._control("button", `remove-${person.id}`, {
            type: "button",
            className: "danger",
            textContent: this._text("removePerson"),
            onclick: () => {
              form.removing = true;
              this._render();
            },
          })
      )
    );
    return node;
  }

  _cancel(id) {
    return this._control("button", `cancel-${id}`, {
      type: "button",
      textContent: this._text("cancel"),
      onclick: () => this._open(null),
    });
  }

  _settingsForm(data) {
    const draft = this._settingsDraft || {
      tolerance: this._typed(data.tolerance),
      show: data.show_person_weight,
    };
    const change = (changes) => {
      this._settingsDraft = Object.assign(draft, changes);
    };
    const submit = (event) => {
      event.preventDefault();
      const tolerance = this._number(draft.tolerance, 0.1, 50);
      if (!tolerance) {
        this._fail({ code: "badTolerance" });
        return;
      }
      this._set(
        "save_settings",
        { tolerance, show_person_weight: draft.show },
        () => {
          this._settingsDraft = null;
        }
      );
    };
    return el("form", { onsubmit: submit },
      this._field(
        "tolerance", "tolerance", "toleranceHelp", draft.tolerance,
        (tolerance) => change({ tolerance }),
        { inputMode: "decimal" }
      ),
      el("label", { className: "check" },
        this._control("input", "show", {
          type: "checkbox",
          checked: draft.show,
          onchange: (event) => change({ show: event.target.checked }),
        }),
        this._text("showWeight")
      ),
      el("div", { className: "actions" },
        this._control("button", "save-settings", {
          className: "main",
          type: "submit",
          textContent: this._text("save"),
        })
      )
    );
  }

  _pending(data, weighing) {
    // The card has its own choice, the page's one applies otherwise.
    const showWeight = this._config.show_person_weight ?? data.show_person_weight;
    const buttons = data.people.map((person) => {
      const usual = showWeight ? this._usual(person, weighing) : null;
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
          el("div", { className: "date", textContent: this._details(data, weighing) })
        ),
        this._deleteButton(weighing, "pending")
      ),
      el("div", { className: "people", role: "group", "aria-label": this._text("whose") }, ...buttons)
    );
  }

  /** Legend of the graph: a click hides or shows someone. */
  _chips(data) {
    const chips = data.people.map((person) => {
      const visible = !this._hidden.has(person.id);
      const latest = person.weighings[person.weighings.length - 1];
      return this._control("button", `toggle-${person.id}`, {
          "aria-pressed": String(visible),
          onclick: () => {
            if (visible) this._hidden.add(person.id);
            else this._hidden.delete(person.id);
            this._remember();
            this._render();
          },
        },
        this._swatch(person),
        el("span", { className: "name", textContent: person.name }),
        latest ? el("small", { textContent: this._weight(latest.weight) }) : null
      );
    });
    return el("div", { className: "chips" }, ...chips);
  }

  _swatch(person) {
    const swatch = el("span", { className: "swatch" });
    swatch.style.setProperty("--person", color(person));
    return swatch;
  }

  /** People hidden stay so in this browser. */
  _remember() {
    try {
      localStorage.setItem(HIDDEN_KEY, JSON.stringify([...this._hidden]));
    } catch (err) {
      // No storage: forgotten when leaving the page.
    }
  }

  // Graph: everyone together, on the same scale

  _view(card, data) {
    const period = this._control("select", "period", {
      "aria-label": this._text("period"),
      onchange: (event) => {
        this._period = event.target.value;
        this._render();
      },
    });
    period.append(
      ...Object.keys(PERIODS).map((key) => el("option", { value: key, textContent: this._text(key) }))
    );
    period.value = this._period;
    card.append(
      el("div", { className: "heading" }, el("h3", { textContent: this._text("chart") }), period)
    );
    if (data.people.length > 1) card.append(this._chips(data));

    const now = Date.now() / 1000;
    const since = now - PERIODS[this._period];
    const shown = data.people
      .filter((person) => data.people.length < 2 || !this._hidden.has(person.id))
      .map((person) => ({ person, points: person.weighings.filter((w) => w.time >= since) }))
      .filter(({ points }) => points.length);
    if (!shown.length) {
      card.append(el("p", { textContent: this._text("noPoints") }));
      return;
    }

    const all = shown.flatMap(({ points }) => points).sort((a, b) => a.time - b.time);
    const selected = this._selection(all);
    const charts = el("div");
    if (this._config.show_chart !== false) {
      // Start at the first weighing rather than with an empty stretch.
      const end = Math.max(now, all[all.length - 1].time);
      const start = Math.min(end - DAY, all[0].time);
      charts.append(this._chart(shown, all, start, end, selected));
    }
    const wide = this._wide && this._config.show_chart !== false;
    card.append(
      el("div", { className: wide ? "view wide" : "view narrow" },
        this._weighing(data, all, selected),
        charts
      )
    );
  }

  /** The weighing selected, else the closest one left, else the latest. */
  _selection(all) {
    const wanted = this._selected;
    if (!wanted) return all[all.length - 1];
    const found = all.find((w) => w.id === wanted.id);
    if (found) return found;
    const same = all.filter((w) => w.person_id === wanted.person_id);
    return (same.length ? same : all).reduce((best, w) =>
      Math.abs(w.time - wanted.time) <= Math.abs(best.time - wanted.time) ? w : best
    );
  }

  _select(weighing) {
    this._selected = weighing;
    this._confirming = null;
    this._render();
  }

  /** Details of the weighing selected, to correct it. */
  _weighing(data, all, weighing) {
    const person = this._control("select", "person", {
      onchange: (event) => {
        this._selected = weighing;
        this._hidden.delete(event.target.value); // or the weighing would vanish
        this._remember();
        this._assign(weighing, data.people.find((p) => p.id === event.target.value));
      },
    });
    person.append(
      ...data.people.map((p) => el("option", { value: p.id, textContent: p.name })),
      el("option", { value: "", textContent: this._text("toAssign") })
    );
    person.value = weighing.person_id;

    const index = all.indexOf(weighing);
    const step = (key, path, target) =>
      this._control("button", key, {
        disabled: this._busy || !target,
        title: this._text(key),
        "aria-label": this._text(key),
        onclick: () => this._select(target),
      }, icon(path));
    const steps = el("div", { className: "steps" },
      step("previous", PREVIOUS, all[index - 1]),
      step("next", NEXT, all[index + 1])
    );
    const owner = data.people.find((p) => p.id === weighing.person_id);
    const details = el("div", { className: "details" },
      el("div", { className: "line" },
        el("div", { className: "grow" },
          el("div", { className: "weight", textContent: this._weight(weighing.weight) }),
          el("div", { className: "date", textContent: this._details(data, weighing) })
        ),
        this._deleteButton(weighing, "details")
      ),
      el("label", {}, this._text("assignedTo"), person),
      steps
    );
    details.style.setProperty("--person", color(owner));
    return details;
  }

  /** `shown`: people and their points; `points`: all of them, by time. */
  _chart(shown, points, start, end, selected) {
    const wide = this._wide && this._config.show_chart !== false;
    // Without the padding of the card, nor the details beside.
    const width = Math.max((this._width || 360) - 34 - (wide ? DETAILS + GAP : 0), 180);
    const height = wide ? 280 : 230;
    const area = { left: 38, right: width - 10, top: 10, bottom: height - 24 };

    // Vertical scale: round steps, and at least 2 kg so that small changes stay small.
    const weights = points.map((w) => w.weight);
    let low = weights.reduce((a, b) => Math.min(a, b));
    let high = weights.reduce((a, b) => Math.max(a, b));
    const missing = Math.max(0, 2 - (high - low)) / 2;
    low -= missing;
    high += missing;
    const step = [0.5, 1, 2, 5, 10, 20, 50].find((s) => (high - low) / s <= 4) || 100;
    low = Math.floor(low / step) * step;
    high = Math.ceil(high / step) * step;

    const x = (time) => area.left + ((time - start) / (end - start)) * (area.right - area.left);
    const y = (weight) =>
      area.bottom - ((weight - low) / (high - low)) * (area.bottom - area.top);
    const places = points.map((w) => [x(w.time), y(w.weight)]);
    const at = ([left, top]) => `${left.toFixed(1)} ${top.toFixed(1)}`;

    const number = new Intl.NumberFormat(this._language, { maximumFractionDigits: 1 });
    const grid = [];
    for (let weight = low; weight <= high + step / 2; weight += step) {
      grid.push(
        shape("line", {
          class: "grid", x1: area.left, x2: area.right, y1: y(weight), y2: y(weight),
        }),
        shape("text", { x: area.left - 6, y: y(weight) + 4, "text-anchor": "end" },
          number.format(weight))
      );
    }
    const anchors = ["start", "middle", "end"];
    anchors.forEach((anchor, i) => {
      const time = start + ((end - start) * i) / 2;
      grid.push(
        shape("text", { x: x(time), y: height - 6, "text-anchor": anchor },
          this._tick(time, end - start))
      );
    });

    // Every dot of someone in a single path: zero-length strokes with round ends.
    const longest = shown.reduce((most, person) => Math.max(most, person.points.length), 0);
    const size = (area.right - area.left) / longest < 20 ? 5 : 8;
    const curves = shown.map(({ person, points: own }) => {
      const spots = own.map((w) => at([x(w.time), y(w.weight)]));
      const dots = spots.map((spot) => `M${spot}h0`).join("");
      return shape("g", { style: `--person: ${color(person)}`, "data-person": person.id },
        shape("path", { class: "curve", d: `M${spots.join("L")}` }),
        shape("path", { class: "ring", d: size === 8 ? dots : "", "stroke-width": size + 4 }),
        shape("path", { class: "dots", d: dots, "stroke-width": size })
      );
    });
    const owner = (w) => shown.find(({ person }) => person.id === w.person_id).person;
    const mark = (index) =>
      shape("g", { style: `--person: ${color(owner(points[index]))}` },
        shape("line", {
          class: "cross", x1: places[index][0], x2: places[index][0], y1: area.top, y2: area.bottom,
        }),
        shape("path", { class: "ring", d: `M${at(places[index])}h0`, "stroke-width": 16 }),
        shape("path", { class: "dots", d: `M${at(places[index])}h0`, "stroke-width": 12 })
      );
    const chosen = points.indexOf(selected);
    const hovered = shape("g");
    const svg = shape("svg", {
        viewBox: `0 0 ${width} ${height}`, tabindex: 0, role: "img",
        "aria-label":
          `${this._text("chart")}, ${owner(selected).name}: ${this._weight(selected.weight)}, ` +
          this._date(selected.time * 1000),
      },
      ...grid,
      ...curves,
      mark(chosen),
      hovered
    );
    svg.dataset.key = "chart";
    const tip = el("div", { className: "tip", hidden: true, "aria-hidden": "true" });

    const nearest = (event) => {
      const box = svg.getBoundingClientRect();
      const left = ((event.clientX - box.left) * width) / box.width;
      const top = ((event.clientY - box.top) * height) / box.height;
      let best = 0;
      let least = Infinity;
      places.forEach(([px, py], index) => {
        // The time matters most; the height tells apart people and close weighings.
        const distance = (px - left) ** 2 + (py - top) ** 2 / 4;
        if (distance < least) {
          least = distance;
          best = index;
        }
      });
      return best;
    };
    svg.addEventListener("pointermove", (event) => {
      if (event.pointerType !== "mouse") return; // a touch selects, the details say the rest
      const index = nearest(event);
      const [left, top] = places[index];
      hovered.replaceChildren(mark(index));
      tip.replaceChildren(
        el("strong", { textContent: this._weight(points[index].weight) }),
        shown.length > 1
          ? el("div", {}, this._swatch(owner(points[index])), owner(points[index]).name)
          : "",
        el("span", { textContent: this._date(points[index].time * 1000) })
      );
      tip.hidden = false;
      // Beside the point, on the side with more room.
      const ratio = (svg.clientWidth || width) / width;
      const before = left > width / 2;
      tip.style.left = before ? "auto" : `${(left + 12) * ratio}px`;
      tip.style.right = before ? `${(width - left + 12) * ratio}px` : "auto";
      tip.style.top = `${Math.min(Math.max(top - 26, 0), height - 76) * ratio}px`;
    });
    svg.addEventListener("pointerleave", () => {
      hovered.replaceChildren();
      tip.hidden = true;
    });
    svg.addEventListener("click", (event) => this._select(points[nearest(event)]));
    svg.addEventListener("keydown", (event) => {
      const move = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (!move) return;
      event.preventDefault();
      this._select(points[Math.min(Math.max(chosen + move, 0), points.length - 1)]);
    });

    return el("div", { className: "chart" }, svg, tip);
  }

  /** Label of the time axis, as precise as the period needs. */
  _tick(time, span) {
    const options =
      span <= 3 * DAY
        ? { weekday: "short", hour: "2-digit", minute: "2-digit" }
        : span <= 300 * DAY
          ? { day: "numeric", month: "short" }
          : { month: "short", year: "numeric" };
    return this._format(time * 1000, options);
  }

  _more(shown) {
    return el("div", { className: "actions" },
      this._control("button", "more", {
        textContent: this._text("more"),
        onclick: () => {
          this._shown = shown + PAGE_SIZE;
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
          main { max-width: 960px; margin: 0 auto; padding: 16px; box-sizing: border-box; }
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
