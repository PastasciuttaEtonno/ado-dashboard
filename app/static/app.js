const $ = (id) => document.getElementById(id);
const DAY = 86400000;
const MAX_LINES = 6; // righe disegnate per ogni repo
const STATUS = {
  completed: "Completata", approved: "Approvata", waiting: "In review",
  draft: "Bozza", changes: "Da modificare", conflicts: "Conflitti",
};
const n = (count, one, many) => `${count}\u00a0${count === 1 ? one : many}`;
const date = (v) => new Date(v).toLocaleDateString("it-IT", { day: "numeric", month: "short" });
const opened = new Map(); // dettagli aperti o chiusi a mano, da mantenere dopo un aggiornamento
let data = null;
let request = 0;

// Tutto il testo passa da nodi di testo: i titoli di Azure DevOps non diventano mai HTML.
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null) node.setAttribute(k, v);
  node.append(...children.flat().filter((c) => c != null));
  return node;
}
const link = (item, text = item.title, attrs = {}) =>
  el("a", { href: item.url, target: "_blank", rel: "noopener", ...attrs }, text);
const empty = (text) => el("p", { class: "empty" }, text);

function details(key, label, attrs, ...children) {
  const { open = false, ...rest } = attrs;
  const d = el("details", rest, el("summary", {}, label), ...children);
  d.open = opened.get(key) ?? open;
  d.firstChild.addEventListener("click", (e) => {
    if (!e.target.closest("a")) opened.set(key, !d.open);
  });
  return d;
}

// Mostra i primi elementi e richiude gli altri, così la pagina non cresce con il lavoro assegnato.
function capped(key, max, nodes, wrap = (x) => x) {
  if (nodes.length <= max + 1) return [wrap(nodes)];
  const rest = nodes.length - max;
  return [wrap(nodes.slice(0, max)), details(key, `Altri ${rest}`, { class: "more" }, wrap(nodes.slice(max)))];
}

const TYPE_ICON = {
  Epic: "epic", Feature: "feature", "User Story": "story", "Product Backlog Item": "story",
  Requirement: "story", Task: "task", Bug: "bug",
};
function icon(name) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("class", "icon");
  svg.setAttribute("aria-hidden", "true");
  svg.append(document.createElementNS(svg.namespaceURI, "use"));
  svg.firstChild.setAttribute("href", `#i-${name}`);
  return svg;
}

const checks = (p) => `${p.failed.length === 1 ? "Controllo fallito" : "Controlli falliti"}: ${p.failed.join(", ")}`;

function prLine(id) {
  const p = data.prs[id];
  const when = p.closed ? `chiusa il ${date(p.closed)}` : `aperta il ${date(p.created)}`;
  return el("span", { class: `pr s-${p.status}` },
    icon(p.closed ? "merge" : "pr"),
    el("span", { class: "pr-title" }, "PR ", link(p, p.title, { class: "pr-link", title: `Apri la PR ${p.id}` })),
    el("span", { class: "pr-status" }, STATUS[p.status] ?? p.status),
    p.failed.length ? el("span", { class: "pr-failed" }, icon("fail"), checks(p)) : null,
    el("span", { class: "soft small" }, `${p.repo}, ${when}${p.mine ? "" : `, di ${p.author}`}`));
}
const prList = (ids) => el("span", { class: "pr-list" }, ids.map(prLine));

const signal = (kind, id) => data.attention.find((a) => a.kind === kind && a.id === id);

// Il colore di una PR è il suo stato. Per le task è colorata solo la scadenza superata.
const tone = (a) => a.kind === "PR" ? (data.prs[a.id].failed.length ? "s-conflicts" : `s-${data.prs[a.id].status}`) : a.level === 0 ? "s-conflicts" : "";

// Le task con il segnale più urgente (proprio o di una loro PR) vanno in cima.
function rank(t) {
  const signals = [signal("Item", t.id), ...t.prs.map((id) => signal("PR", id))].filter(Boolean);
  if (signals.length) return Math.min(...signals.map((a) => a.level));
  return t.prs.some((id) => !data.prs[id].closed) ? 3 : 4;
}

// Epic, Feature e User Story di solito non hanno PR proprie: mostra a che punto sono i figli.
const progress = (children) => children.length ? el("span", { class: "soft" },
  `${children.filter((w) => w.closed).length} di ${children.length} attività figlie concluse`) : "";

const MAX_PRS = 3; // PR sempre visibili sotto ogni attività; le altre nel dettaglio

const item = (id) => data.tasks.find((t) => t.id === id) ?? data.nodes[id];
const typeIcon = (w) => icon(TYPE_ICON[w.type] ?? "item");
const idLink = (w) => link(w, String(w.id), { class: "id", title: `Apri ${w.type} ${w.id} in Azure DevOps` });

// Il percorso nel backlog, dalla cima fino al padre diretto. Ogni livello è un link.
const pathLine = (t) => t.path.length ? el("span", { class: "path small" }, t.path.map(item).map((w) =>
  el("span", { class: "step" }, typeIcon(w), link(w, w.title, { title: `${w.type} ${w.id}, ${w.state}` })))) : null;

const childLine = (w) => el("li", { class: w.closed ? "closed" : null },
  link(w), el("span", { class: "soft" }, ` ${w.type} ${w.id}, ${w.state}`));

function head(t, inTree) {
  const prs = [...t.prs].sort((a, b) => !!data.prs[a].closed - !!data.prs[b].closed || b - a);
  const own = signal("Item", t.id);
  return { rest: prs.slice(MAX_PRS), cells: [
    el("span", { class: "soft type" }, typeIcon(t), t.type),
    el("span", { class: "name" }, idLink(t), t.title),
    el("span", { class: "progress" }, progress(t.links.child)),
    el("span", { class: `reason state ${own ? tone(own) : ""}` }, own ? own.reason : t.state),
    inTree ? null : pathLine(t),
    prs.length ? el("span", { class: "linked" }, prList(prs.slice(0, MAX_PRS)),
      prs.length > MAX_PRS ? el("span", { class: "soft small" }, `e altre ${prs.length - MAX_PRS} nel dettaglio`) : null) : null,
  ] };
}

// Il testo dell'attività si legge solo aprendola; dopo un aggiornamento resta visibile mentre si rilegge.
const texts = new Map(); // id -> { sections, at }

function textBlock(id) {
  const box = el("div", { class: "text" });
  const key = `x${id}`;
  const line = (text) => box.replaceChildren(el("p", { class: "soft small" }, text));
  const draw = () => {
    const hit = texts.get(id);
    if (!hit) return line("Carico il testo…");
    if (!hit.sections.length) return line("Nessuna descrizione.");
    const full = !!opened.get(key);
    box.classList.toggle("full", full);
    box.replaceChildren(...hit.sections.flatMap((s) => [
      el("p", { class: "soft small" }, s.title), el("div", { class: "prose" }, s.text)]));
    if (!full && ![...box.querySelectorAll(".prose")].some((x) => x.scrollHeight > x.clientHeight + 1)) return;
    const button = el("button", {}, full ? "Mostra meno" : "Mostra tutto");
    button.addEventListener("click", () => {
      opened.set(key, !full);
      draw();
      box.querySelector("button")?.focus();
    });
    box.append(button);
  };
  const show = async () => {
    draw();
    const before = texts.get(id), at = data.generatedAt;
    if (before?.at === at) return;
    try {
      const r = await fetch(`/api/items/${id}/text`);
      const body = await r.json();
      if (!r.ok) throw new Error(body.error ?? `Errore ${r.status}.`);
      texts.set(id, { sections: body.sections, at });
      if (JSON.stringify(before?.sections) !== JSON.stringify(body.sections)) draw();
    } catch (e) {
      if (!before) line(`Testo non caricato. ${e instanceof TypeError ? "La dashboard non risponde." : e.message}`);
    }
  };
  if (texts.has(id)) draw();
  return { box, show };
}

// Aggiunge il testo a un <details>, da leggere la prima volta che si apre.
function withText(id, build) {
  const text = textBlock(id);
  const d = build(text.box);
  d.addEventListener("toggle", () => d.open && text.show());
  return d;
}

function taskRow(t, inTree = false) {
  const { rest, cells } = head(t, inTree);
  const facts = [t.state, t.sprint, t.due && `scade il ${date(t.due)}`];
  const linked = [...t.links.child, ...t.links.related];
  return withText(t.id, (text) => details(`t${t.id}`, cells, { class: "row" }, el("div", { class: "inside" },
    el("p", { class: "soft small" }, facts.filter(Boolean).join(", "), ". ",
      link(t, "Apri in Azure DevOps", { class: "open-link" })),
    inTree ? pathLine(t) : null,
    text,
    rest.length ? prList(rest) : null,
    linked.length ? el("div", { class: "small" }, el("p", { class: "soft" }, "Attività collegate"),
      el("ul", {}, linked.map(childLine))) : null)));
}

// Come nel backlog: gli elementi superiori fanno da rami, anche quando sono assegnati ad altri.
function tree(tasks, showAll) {
  const shown = new Map(tasks.map((t) => [t.id, t]));
  const nodes = new Map();
  const roots = [];
  const place = (id, parent) => {
    if (nodes.has(id)) return nodes.get(id);
    const node = { id, children: [], rank: 9, count: 0, doing: 0 };
    nodes.set(id, node);
    (parent ? parent.children : roots).push(node);
    return node;
  };
  for (const t of tasks) {
    const chain = [];
    for (const id of [...t.path, t.id]) chain.push(place(id, chain.at(-1)));
    for (const node of chain) {
      node.rank = Math.min(node.rank, rank(t));
      if (node.id !== t.id) { node.count += 1; node.doing += t.group === "doing"; }
    }
  }
  const draw = (list, key) => capped(key, showAll ? Infinity : 8,
    list.sort((a, b) => a.rank - b.rank).map(row), (x) => el("div", {}, x));
  const row = (node) => {
    const t = shown.get(node.id);
    if (!node.children.length) return taskRow(t, true);
    const w = item(node.id);
    const { rest, cells } = t ? head(t, true) : { rest: [], cells: [
      el("span", { class: "soft type" }, typeIcon(w), w.type),
      el("span", { class: "name context" }, idLink(w), w.title),
      el("span", { class: "progress soft" }, `${node.count} per te`),
      el("span", { class: "reason soft" }, [w.state, w.assignee].filter(Boolean).join(", ")),
    ] };
    const drawn = new Set(node.children.map((c) => c.id));
    const others = t ? [...t.links.child.filter((c) => !drawn.has(c.id)), ...t.links.related] : [];
    // Aperto se dentro c'è qualcosa in corso; i rami solo da iniziare restano chiusi.
    return details(`${showAll ? "s" : "n"}${node.id}`, cells, { class: "row", open: showAll || node.doing > 0 },
      el("div", { class: "children" },
        withText(node.id, (text) => details(`d${node.id}`, "Leggi il testo", { class: "others small" }, text)),
        rest.length ? prList(rest) : null, ...draw(node.children, `more${node.id}`),
        others.length ? details(`o${node.id}`, `Altre attività collegate: ${others.length}`, { class: "others small" },
          el("ul", {}, others.map(childLine))) : null));
  };
  return draw(roots, "roots");
}

const prText = (id) => [id, data.prs[id].title, STATUS[data.prs[id].status]];
const hasAll = (values, words) => {
  const text = values.join(" ").toLowerCase();
  return words.every((w) => text.includes(w));
};
function matches(t, words) {
  return hasAll([t.id, t.title, t.type, t.state, t.sprint, t.project,
    ...t.path.flatMap((id) => [id, item(id).title]), ...t.prs.flatMap(prText)], words);
}

const TYPE_ORDER = ["Epic", "Feature", "User Story", "Product Backlog Item", "Requirement", "Issue", "Task", "Bug"];
const picked = new Set(); // tipi scelti; vuoto = tutti

let sprintOnly = localStorage.getItem("sprint") === "1";
// Senza uno sprint in corso il filtro non c'è, e non deve nascondere nulla.
const inScope = () => {
  const current = data.tasks.filter((t) => t.sprintEnd);
  return sprintOnly && current.length ? current : data.tasks;
};

function renderSprint() {
  const current = data.tasks.filter((t) => t.sprintEnd);
  const names = [...new Map(current.map((t) => [t.sprint, t.sprintEnd]))];
  $("sprint").hidden = !current.length;
  $("sprint").setAttribute("aria-pressed", sprintOnly);
  $("sprint").replaceChildren("Sprint corrente", el("span", { class: "count" }, String(current.length)));
  $("sprint").title = names.map(([name, end]) => `${name}, fino al ${date(end)}`).join("; ");
  if (names.length === 1) $("meta").append(` ${names[0][0]} finisce il ${date(names[0][1])}.`);
}

function renderTypes() {
  const counts = new Map(data.tasks.map((t) => [t.type, 0]));
  for (const t of inScope()) counts.set(t.type, (counts.get(t.type) ?? 0) + 1);
  for (const type of picked) if (!counts.has(type)) picked.delete(type);
  const place = (type) => (TYPE_ORDER.indexOf(type) + 1) || TYPE_ORDER.length + 1;
  const types = [...counts.keys()].sort((a, b) => place(a) - place(b) || a.localeCompare(b));
  const buttons = new Map();
  const sync = () => buttons.forEach((b, type) =>
    b.setAttribute("aria-pressed", type === null ? picked.size === 0 : picked.has(type)));
  const button = (type, label, count) => {
    const b = el("button", {}, label, el("span", { class: "count" }, String(count)));
    b.addEventListener("click", () => {
      if (type === null) picked.clear();
      else if (!picked.delete(type)) picked.add(type);
      sync();
      renderWork();
    });
    buttons.set(type, b);
    return b;
  };
  $("types").hidden = types.length < 2;
  $("types").replaceChildren(button(null, "Tutti", inScope().length),
    ...types.map((type) => button(type, type, counts.get(type))));
  sync();
}

let view = localStorage.getItem("view") === "list" ? "list" : "tree";
function setView(next) {
  view = next;
  localStorage.setItem("view", next);
  syncView();
  if (data) renderWork();
}
const syncView = () => document.querySelectorAll("#view button").forEach((b) =>
  b.setAttribute("aria-pressed", b.dataset.view === view));

function renderWork() {
  const words = $("search").value.toLowerCase().split(/\s+/).filter(Boolean);
  // L'ordine è stabile: a parità di urgenza resta prima la task modificata più di recente.
  const scope = inScope();
  const filtered = picked.size > 0 || scope !== data.tasks;
  const tasks = scope.filter((t) => !picked.size || picked.has(t.type)).map((t) => [rank(t), t]).sort((a, b) => a[0] - b[0]).map((x) => x[1]);
  const attached = new Set(data.tasks.flatMap((t) => t.prs));
  // Con un filtro si guardano solo le attività: le PR senza attività non hanno tipo né sprint.
  const loose = filtered ? [] : data.open.filter((id) => !attached.has(id));
  if (words.length) {
    const found = tasks.filter((t) => matches(t, words));
    const prs = loose.filter((id) => hasAll(prText(id), words));
    if (!found.length && !prs.length) return $("work").replaceChildren(empty(filtered
      ? "Nessun risultato con i filtri scelti." : "Nessun risultato tra attività e PR aperte."));
    return $("work").replaceChildren(...(view === "tree" ? tree(found, true) : found.map((t) => taskRow(t))), ...(prs.length
      ? [el("div", { class: "group" }, el("p", { class: "soft" }, "PR senza una tua attività"), prList(prs))] : []));
  }
  if (view === "tree") {
    return $("work").replaceChildren(
      ...(tasks.length ? tree(tasks, picked.size > 0) : [empty(filtered ? "Nessuna attività con i filtri scelti." : "Nessuna attività assegnata.")]),
      ...(loose.length ? [details("loose", `PR senza una tua attività: ${loose.length}`, { class: "group" }, prList(loose))] : []));
  }
  const doing = tasks.filter((t) => t.group === "doing");
  const todo = tasks.filter((t) => t.group === "todo");
  const list = (nodes) => el("div", {}, nodes);
  const group = (key, label, ...children) => details(key, label, { class: "group" }, ...children);
  $("work").replaceChildren(
    ...(doing.length ? capped("doing", 7, doing.map((t) => taskRow(t)), list) : [empty("Nessuna attività in corso.")]),
    ...(loose.length ? [group("loose", `PR senza una tua attività: ${loose.length}`, prList(loose))] : []),
    ...(todo.length ? [group("todo", `Da iniziare: ${todo.length}`, ...capped("todo-more", 10, todo.map((t) => taskRow(t)), list))] : []));
}

let prView = ["open", "done"].includes(localStorage.getItem("prs")) ? localStorage.getItem("prs") : "all";
const syncPrView = () => document.querySelectorAll("#pr-view button").forEach((b) =>
  b.setAttribute("aria-pressed", b.dataset.prs === prView));

function renderLanes() {
  const words = $("search-repo").value.toLowerCase().split(/\s+/).filter(Boolean);
  const all = prView === "all" ? [...data.open, ...data.done] : data[prView];
  if (!all.length) return $("lanes").replaceChildren(empty({
    open: "Nessuna PR aperta.", done: "Nessuna PR chiusa in questo periodo.", all: "Nessuna PR in questo periodo.",
  }[prView]));
  const ids = all.filter((id) => hasAll([data.prs[id].repo, data.prs[id].project], words));
  if (!ids.length) return $("lanes").replaceChildren(empty("Nessun repo con tue PR corrisponde."));
  const end = new Date(data.generatedAt).getTime();
  const start = end - data.days * DAY;
  const at = (t) => (Math.max(0, t - start) / (end - start)) * 100;

  const repos = new Map();
  for (const id of ids) {
    const p = data.prs[id];
    const key = `${p.project}/${p.repo}`;
    if (!repos.has(key)) repos.set(key, []);
    repos.get(key).push(p);
  }
  const lanes = [...repos].sort((a, b) => b[1].length - a[1].length).map(([key, prs]) => {
    const time = (p) => [new Date(p.created).getTime(), p.closed ? new Date(p.closed).getTime() : end];
    const lines = []; // intervalli già occupati in ogni riga della corsia
    // Le PR aperte, poi le completate più recenti: sono le prime a trovare posto.
    const ordered = [...prs].sort((a, b) => !!a.closed - !!b.closed || time(b)[1] - time(a)[1] || time(a)[0] - time(b)[0]);
    const bars = ordered.map((p) => {
      const [from, to] = time(p).map(at);
      const left = Math.min(from, 98.5);
      const right = Math.max(to, left + 1.5) + 0.5;
      let line = lines.findIndex((l) => l.every(([a, b]) => right <= a || left >= b));
      if (line < 0) {
        if (lines.length === MAX_LINES) return null;
        line = lines.push([]) - 1;
      }
      lines[line].push([left, right]);
      const label = `${p.title}. ${STATUS[p.status]}, aperta il ${date(p.created)}` +
        (p.closed ? `, chiusa il ${date(p.closed)}` : "");
      return link(p, "", {
        class: `bar s-${p.status}${p.closed ? "" : " open"}`, title: label, "aria-label": label,
        style: `left:${left}%;width:${Math.max(to - left, 0)}%;top:${line * 13}px`,
      });
    });
    const hidden = bars.filter((b) => !b).length;
    // Dalla più recente, secondo la data mostrata: chiusura, oppure apertura se è ancora aperta.
    const shownDate = (p) => new Date(p.closed ?? p.created);
    const byDate = [...prs].sort((a, b) => shownDate(b) - shownDate(a));
    const done = prs.filter((p) => p.closed).length;
    const active = prs.length - done;
    const counts = [done && n(done, "completata", "completate"), active && n(active, "aperta", "aperte")];
    return el("div", { class: "lane" },
      el("div", {}, el("h3", {}, icon("repo"), prs[0].repo),
        el("div", { class: "soft small" }, counts.filter(Boolean).join(", "))),
      el("div", { class: "track", style: `height:${lines.length * 13}px` }, bars),
      details(`r${key}`, hidden ? `Elenco delle PR (${hidden} non disegnate)` : "Elenco delle PR", {}, el("ul", {}, byDate.map((p) => el("li", {},
        link(p), " ", el("span", { class: `state s-${p.status}` }, STATUS[p.status]),
        el("span", { class: "soft" }, p.closed ? ` il ${date(p.closed)}` : ` dal ${date(p.created)}`),
        p.items.length ? el("div", { class: "soft small" }, "Per ",
          p.items.flatMap((w, i) => [i ? ", " : "", link(w)])) : null)))));
  });
  const ticks = [0, 0.25, 0.5, 0.75, 1].map((f) =>
    el("span", { style: `left:${f * 100}%` }, f === 1 ? "oggi" : date(start + f * (end - start))));
  const key = (cls, text) => el("span", {}, el("i", { class: `bar ${cls}` }), text);
  $("lanes").replaceChildren(el("div", {},
    el("div", { class: "axis soft small" }, el("div", {}), el("div", {}, ticks)), ...capped("repos", words.length ? Infinity : 5, lanes, (x) => el("div", {}, x)),
    el("div", { class: "legend soft small" }, key("s-completed", "Completata"), key("s-approved open", "Approvata"),
      key("s-waiting open", "In review"), key("s-changes open", "Da modificare"),
      key("s-conflicts open", "Conflitti"), key("s-draft open", "Bozza"))));
}

function render() {
  const focused = document.activeElement?.closest("#work .row")?.querySelector(".id")?.textContent;
  const doing = data.tasks.filter((t) => t.group === "doing").length;
  $("headline").textContent = `${n(doing, "attività", "attività")} in corso, ` +
    `${n(data.open.length, "PR aperta", "PR aperte")}, ${n(data.done.length, "completata", "completate")} ` +
    `negli ultimi ${data.days} giorni`;
  const time = new Date(data.generatedAt).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit" });
  $("meta").textContent = `${data.user}, organizzazione ${data.org}. Aggiornato alle ${time}.`;
  const list = (cls) => (nodes) => el("ul", { class: cls }, nodes);
  for (const [box, turn, none] of [["mine", "me", "Niente da fare adesso."], ["others", "others", "Nessuna tua PR in review."]]) {
    const items = data.attention.filter((a) => a.turn === turn);
    $(box).replaceChildren(...(items.length
      ? capped(box, 6, items.map((a) => el("li", {},
        el("div", {}, link(a), el("span", { class: "soft" }, ` ${a.label} ${a.id}`)),
        el("div", { class: `reason state ${tone(a)}` }, a.reason))), list("signals"))
      : [empty(none)]));
  }
  renderSprint();
  renderTypes();
  renderWork();
  renderLanes();
  $("main").hidden = false;
  if (focused) [...document.querySelectorAll("#work .row > summary")]
    .find((x) => x.querySelector(".id").textContent === focused)?.focus({ preventScroll: true });
  $("copy").disabled = false;
}

function notices(error) {
  const list = error ? [[error, "notice error"]] : [];
  if (data?.demo) list.push(["Dati di esempio. Per vedere i tuoi, imposta ADO_ORG e ADO_PAT nel file .env.", "notice"]);
  for (const w of data?.warnings ?? []) list.push([w, "notice"]);
  $("notices").replaceChildren(...list.map(([text, cls]) => el("p", { class: cls }, text)));
}

// Segue il filtro "Sprint corrente"; ricerca e tipo servono solo a guardare, non a riferire.
function summary() {
  const pr = (id) => `- ${data.prs[id].title} (${data.prs[id].repo}, PR ${id})`;
  const part = (title, lines) => (lines.length ? [`${title}:`, ...lines, ""] : []);
  const scope = inScope();
  const task = (t) => `- ${t.title} (${t.type} ${t.id}, ${t.state})` +
    (t.path.length ? `\n  in ${t.path.map((id) => item(id).title).join(" / ")}` : "");
  const group = (name) => scope.filter((t) => t.group === name).map(task);
  const sprints = scope === data.tasks ? []
    : [...new Set(scope.map((t) => `${t.sprint}, fino al ${date(t.sprintEnd)}`))];
  return [
    ...sprints, `PR degli ultimi ${data.days} giorni`, "",
    ...part("PR completate", data.done.map(pr)),
    ...part("PR aperte", data.open.map((id) => `${pr(id)}: ${STATUS[data.prs[id].status].toLowerCase()}` +
      (data.prs[id].failed.length ? `, ${checks(data.prs[id]).toLowerCase()}` : ""))),
    ...part("Attività in corso", group("doing")),
    ...(sprints.length ? part("Da iniziare nello sprint", group("todo")) : []),
  ].join("\n").trim();
}

// Notifiche: a ogni lettura confronta i controlli delle tue PR con quelli della lettura precedente.
const canNotify = "Notification" in window;
let notifyOn = canNotify && Notification.permission === "granted" && localStorage.getItem("notify") === "1";
let lastChecks = null; // id della PR -> { state, failed }; la prima lettura fa solo da confronto

function checkChanges() {
  const now = new Map(), changes = [];
  for (const id of data.open) {
    const p = data.prs[id], before = lastChecks?.get(id);
    if (p.checks === "unknown") { // esito non letto: resta valido quello di prima
      if (before) now.set(id, before);
      continue;
    }
    now.set(id, { state: p.checks, failed: p.failed });
    if (!lastChecks) continue;
    const failed = p.failed.filter((name) => !before?.failed.includes(name));
    if (failed.length) changes.push([p, checks({ failed })]);
    else if (p.checks === "passed" && before?.state !== "passed") changes.push([p, "Tutti i controlli passati"]);
  }
  // Con il completamento automatico la PR si chiude appena i controlli passano.
  for (const id of data.done) {
    const before = lastChecks?.get(id);
    if (before && ["pending", "failed"].includes(before.state)) changes.push([data.prs[id], "PR completata"]);
  }
  lastChecks = now;
  return changes;
}

function notify(title, body, tag, url) {
  try {
    const n = new Notification(title, { body, tag });
    n.onclick = () => { url ? window.open(url, "_blank", "noopener") : window.focus(); n.close(); };
  } catch { /* alcuni browser per telefono non le permettono da una pagina */ }
}

function syncNotify() {
  $("notify").hidden = !canNotify;
  $("notify").setAttribute("aria-pressed", notifyOn);
}

let lastLoad = 0;

async function load(refresh = false) {
  lastLoad = Date.now();
  const mine = ++request;
  const days = document.querySelector("[name=days]:checked").value;
  $("main").classList.add("loading");
  $("refresh").disabled = true;
  try {
    const r = await fetch(`/api/dashboard?days=${days}&refresh=${refresh}`);
    const body = await r.json();
    if (mine !== request) return;
    if (!r.ok) throw new Error(body.error ?? `Errore ${r.status}.`);
    data = body;
    render();
    notices();
    const changes = checkChanges();
    if (notifyOn) for (const [p, text] of changes) notify(text, `${p.title} (${p.repo}, PR ${p.id})`, `pr-${p.id}`, p.url);
  } catch (e) {
    if (mine !== request) return;
    const text = e instanceof TypeError ? "La dashboard non risponde. Controlla che il container sia avviato." : e.message;
    notices(data ? `${text} I dati mostrati sono quelli dell'ultimo aggiornamento.` : text);
    if (!data) $("headline").textContent = "Non riesco a leggere Azure DevOps";
  } finally {
    if (mine === request) {
      $("main").classList.remove("loading");
      $("refresh").disabled = false;
    }
  }
}

$("period").addEventListener("change", () => load());
$("view").addEventListener("click", (e) => e.target.dataset.view && setView(e.target.dataset.view));
syncView();
$("sprint").addEventListener("click", () => {
  sprintOnly = !sprintOnly;
  localStorage.setItem("sprint", sprintOnly ? "1" : "0");
  $("sprint").setAttribute("aria-pressed", sprintOnly);
  renderTypes();
  renderWork();
});
$("search").addEventListener("input", () => data && renderWork());
$("pr-view").addEventListener("click", (e) => {
  if (!e.target.dataset.prs) return;
  prView = e.target.dataset.prs;
  localStorage.setItem("prs", prView);
  syncPrView();
  if (data) renderLanes();
});
syncPrView();
$("search-repo").addEventListener("input", () => data && renderLanes());
$("refresh").addEventListener("click", () => load(true));
$("copy").addEventListener("click", async () => {
  let text = "Copiato";
  try { await navigator.clipboard.writeText(summary()); } catch { text = "Copia non riuscita"; }
  $("copy").textContent = text;
  setTimeout(() => ($("copy").textContent = "Copia riepilogo"), 1800);
});
$("notify").addEventListener("click", async () => {
  if (!notifyOn && await Notification.requestPermission() !== "granted") {
    $("notify").textContent = "Bloccate dal browser";
    setTimeout(() => ($("notify").textContent = "Notifiche"), 2500);
    return;
  }
  notifyOn = !notifyOn;
  localStorage.setItem("notify", notifyOn ? "1" : "0");
  syncNotify();
  if (notifyOn) notify("Notifiche attive", "Ti avviso quando i controlli di una tua PR falliscono o passano. Tieni aperta questa scheda.", "attive");
});
syncNotify();

// Dati nuovi ogni 5 minuti mentre la pagina è visibile e quando ci torni.
// Con le notifiche attive ogni 2 minuti, anche con la scheda in secondo piano.
function tick(minutes) {
  if (Date.now() - lastLoad >= minutes * 60000 - 5000) load(); // 5 secondi di margine sul timer
}
setInterval(() => { if (notifyOn) tick(2); else if (!document.hidden) tick(5); }, 60000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) tick(2); });

function move(step) {
  const stops = [...document.querySelectorAll(".signals a, #work .row > summary")].filter((x) => x.checkVisibility());
  const here = stops.indexOf(document.activeElement.closest(".row > summary") ?? document.activeElement);
  const next = stops[here < 0 ? (step > 0 ? 0 : stops.length - 1) : here + step];
  next?.focus();
  next?.scrollIntoView({ block: "nearest" });
}
const inRow = (selector) => document.activeElement.closest(".row > summary")?.querySelector(selector);
const SHORTCUTS = {
  j: () => move(1),
  k: () => move(-1),
  o: () => (inRow(".id") ?? document.activeElement.closest(".signals a"))?.click(),
  p: () => inRow(".pr-link")?.click(),
  "/": () => $("search").focus(),
  s: () => $("sprint").hidden || $("sprint").click(),
  v: () => setView(view === "tree" ? "list" : "tree"),
  r: () => $("refresh").click(),
  t: () => $("theme").click(),
  "?": () => $("help").showModal(),
};
document.addEventListener("keydown", (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey || e.isComposing || $("help").open) return;
  if (e.target.matches("input[type=search]")) {
    if (e.key === "Escape") {
      e.target.value = "";
      e.target.dispatchEvent(new Event("input"));
      e.target.blur();
    }
    return;
  }
  const run = data && SHORTCUTS[e.key.toLowerCase()];
  if (!run) return;
  e.preventDefault();
  run();
});
$("keys").addEventListener("click", () => $("help").showModal());
load();
