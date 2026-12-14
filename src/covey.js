const $ = (id) => document.getElementById(id);
const names = { pi: "Pi", codex: "Codex", claude: "Claude Code" };
let traces = [],
  groups = new Map(),
  photos = {},
  active = "",
  selected = 0,
  expanded = false;
function node(parent, tag, text, cls = "") {
  const el = document.createElement(tag);
  el.className = cls;
  if (text != null) el.textContent = text;
  parent.append(el);
  return el;
}
const shortDate = new Intl.DateTimeFormat("en-GB", {
  day: "2-digit",
  month: "short",
  hour: "2-digit",
  minute: "2-digit",
});
const stamp = (v) =>
  Number.isFinite(Date.parse(v))
    ? shortDate.format(new Date(v))
    : v || "Unknown";
const titleKey = (t) => "covey-title:" + t.trace_id;
const title = (t) =>
  localStorage.getItem(titleKey(t)) ||
  t.title ||
  groups
    .get(t.trace_id)
    .find((s) => s.role === "user")
    ?.content?.trim() ||
  t.run_id;

const duration = (n) => (n < 1000 ? n + " ms" : (n / 1000).toFixed(2) + " s");
const actionPaths = {
  Prompt: "M5 4h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H9l-6 4V6a2 2 0 0 1 2-2Z",
  Reply: "m10 5-7 6 7 6v-4c6 0 9 2 11 6-1-8-4-10-11-10Z",
  "Tool call":
    "M21 6.5a6 6 0 0 1-7.7 7.7l-6.6 6.6a2.5 2.5 0 0 1-3.5-3.5l6.6-6.6A6 6 0 0 1 17.5 3l-4 4 .6 2.9 2.9.6Z",
  Query: "M17 10a7 7 0 1 1-14 0 7 7 0 0 1 14 0Zm-2 5 6 6",
  Result: "M20 5v7a3 3 0 0 1-3 3H4m5-5-5 5 5 5",
  Error: "M22 12a10 10 0 1 1-20 0 10 10 0 0 1 20 0ZM12 7v6m0 4v-.1",
};
function symbol(parent, d, cls) {
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("class", cls);
  const path = document.createElementNS(svg.namespaceURI, "path");
  path.setAttribute("d", d);
  svg.append(path);
  parent.append(svg);
}
function actionLabel(parent, kind, text, cls) {
  const el = node(parent, "span", null, cls + " actionLabel");
  if (Object.hasOwn(actionPaths, kind))
    symbol(el, actionPaths[kind], "actionIcon");
  node(el, "span", text, "clip");
  return el;
}
function avatar(parent, agent, person, context) {
  const text = agent ? names[agent] : person || "User input";
  const icon = node(parent, "span", null, "avatar " + (agent || "person"));
  icon.title = context || text;
  icon.setAttribute("role", "img");
  icon.setAttribute("aria-label", icon.title);
  const url = person && Object.hasOwn(photos, person) ? photos[person] : null;
  if (!agent) {
    if (person) icon.textContent = person[0].toUpperCase();
    else
      symbol(
        icon,
        "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0ZM4 21a8 8 0 0 1 16 0",
        "anonymous",
      );
    if (
      typeof url === "string" &&
      /^data:image\/(png|jpeg);base64,/.test(url)
    ) {
      const img = node(icon, "img");
      img.alt = "";
      img.onerror = () => img.remove();
      img.src = url;
    }
  } else if (agent === "pi") icon.textContent = "π";
  else {
    const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
    svg.setAttribute("viewBox", "0 0 24 24");
    const path = document.createElementNS(svg.namespaceURI, "path");
    path.setAttribute("fill", "none");
    path.setAttribute("stroke", "currentColor");
    path.setAttribute("stroke-width", "2.2");
    path.setAttribute(
      "d",
      agent === "codex"
        ? "M5 18a5 5 0 0 1 0-10 7 7 0 0 1 13 0 5 5 0 0 1 0 10H5M7 10l3 3-3 3m5-1h5"
        : Array.from(
            { length: 16 },
            (_, i) =>
              "M12 12L" +
              (12 + 10 * Math.cos((i * Math.PI) / 8)) +
              " " +
              (12 + 10 * Math.sin((i * Math.PI) / 8)),
          ).join(""),
    );
    svg.append(path);
    icon.append(svg);
  }
}
function pair(parent, t) {
  const icons = node(parent, "span", null, "pair");
  avatar(icons, null, t.contributor);
  avatar(icons, t.agent);
}
function markText(parent, content, q) {
  const pos = q ? content.toLowerCase().indexOf(q) : -1;
  if (pos < 0) parent.textContent = content;
  else {
    parent.append(content.slice(0, pos));
    node(parent, "mark", content.slice(pos, pos + q.length));
    parent.append(content.slice(pos + q.length));
  }
}
// Pair only unambiguous IDs. Lanes describe overlapping intervals, not parentage.
function layout(spans) {
  const pending = new Map(),
    links = new Map(),
    lanes = [],
    rows = [];
  let min = Infinity,
    max = -Infinity;
  for (const [i, s] of spans.entries()) {
    const ms = Date.parse(s.timestamp);
    if (Number.isFinite(ms)) {
      min = Math.min(min, ms);
      max = Math.max(max, ms);
    }
    rows.push({ ms, s });
    if (!s.call_id) continue;
    if (s.role === "tool_call") {
      const ids = pending.get(s.call_id) || [];
      ids.push(i);
      pending.set(s.call_id, ids);
    } else if (s.role === "tool_result") {
      const ids = pending.get(s.call_id) || [];
      const fits = ids.filter((j) =>
        ["agent", "instance", "tool"].every(
          (k) => !s[k] || !spans[j][k] || spans[j][k] === s[k],
        ),
      );
      if (fits.length === 1) {
        const j = fits[0];
        links.set(j, i);
        links.set(i, j);
        ids.splice(ids.indexOf(j), 1);
      } else if (fits.length > 1) pending.delete(s.call_id);
    }
  }
  for (const [i, row] of rows.entries()) {
    const j = links.get(i);
    if (j > i) {
      let free = lanes.indexOf(null);
      if (free < 0) free = lanes.length;
      lanes[free] = j;
    }
    row.lanes = lanes
      .slice(0, 4)
      .map((n) =>
        n === null ? "blank" : n === i ? "stop" : n === j ? "start" : "through",
      );
    while (row.lanes.at(-1) === "blank") row.lanes.pop();
    if (j < i) lanes[lanes.indexOf(i)] = null;
    row.peer = j;
    if (j !== undefined) {
      const elapsed = rows[Math.max(i, j)].ms - rows[Math.min(i, j)].ms;
      if (elapsed >= 0) row.elapsed = elapsed;
    }
  }
  return { rows, min, max };
}
let view = "all",
  project = "",
  chosenId = "",
  schema = [],
  person = "",
  relation = "traces";
const labels = { all: "All traces", schema: "Schema" };
const collapsed = new Set(),
  showAll = new Set();
let projects = [];
function theme(mode) {
  document.documentElement.dataset.theme = mode;
  $("theme").textContent = mode === "light" ? "☾ Dark" : "☼ Light";
  localStorage.setItem("covey-theme", mode);
}
theme(localStorage.getItem("covey-theme") || "dark");
$("theme").onclick = () =>
  theme(document.documentElement.dataset.theme === "light" ? "dark" : "light");
function go(next, id = "", read = true) {
  view = next;
  chosenId = id;
  const hash = id || next;
  if (location.hash.slice(1) !== hash) history.pushState(null, "", "#" + hash);
  $("panel").classList.toggle("reading", read);
  $("notice").textContent = "";
  render();
}
function route() {
  const hash = location.hash.slice(1);
  const t = traces.find((t) => t.trace_id === hash);
  chosenId = t?.trace_id || "";
  person = project = "";
  view = hash === "schema" ? "schema" : "all";
  if (
    hash &&
    !t &&
    !["all", "schema", "inbox", "reviewed", "notes"].includes(hash)
  )
    $("notice").textContent = "Linked trace unavailable.";
  $("panel").classList.add("reading");
}
function button(parent, label, action, cls = "") {
  const b = node(parent, "button", label, cls);
  b.onclick = action;
  return b;
}
for (const b of document.querySelectorAll("[data-view]"))
  b.onclick = () => {
    $("search").value = "";
    person = project = "";
    collapsed.clear();
    go(b.dataset.view);
  };
async function patch(t, key, value) {
  const res = await fetch("/review", {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Covey-Edit": "1" },
    body: JSON.stringify({
      trace_id: t.trace_id,
      revision: t.revision,
      [key]: value,
    }),
  });
  if (!res.ok)
    throw Error(
      res.status === 409
        ? "This trace changed. Copy your draft and refresh."
        : "Could not save. Check the connection or shorten the text.",
    );
  Object.assign(t, await res.json());
  if (!projects.includes(t.project)) t.project = "Unassigned";
}
let editing = null;
function closeEditor() {
  editing = null;
  $("editor").hidden = true;
  $("body").value = "";
}
function edit(t) {
  const field = $("body");
  if (
    editing &&
    editing.trace_id !== t.trace_id &&
    (field.value !== (editing.notes || "") || $("save").disabled)
  ) {
    $("problem").textContent =
      "Save or cancel this note before opening another.";
    field.focus();
    return;
  }
  if (editing?.trace_id !== t.trace_id) {
    editing = t;
    field.value = t.notes || "";
    $("problem").textContent = "";
  }
  $("editTitle").replaceChildren();
  pair($("editTitle"), t);
  node($("editTitle"), "span", title(t), "clip").title = title(t);
  $("editor").hidden = false;
  field.focus();
  document
    .querySelector(".entry[aria-current=true]")
    ?.scrollIntoView({ block: "nearest" });
}
$("cancel").onclick = () => {
  if (!$("save").disabled) closeEditor();
};
$("form").onsubmit = async (e) => {
  e.preventDefault();
  if (!editing || $("save").disabled) return;
  const t = editing,
    field = $("body");
  $("save").disabled = field.readOnly = true;
  try {
    const v = field.value.trim();
    if (v !== (t.notes || "")) {
      await patch(t, "notes", v);
      const current = traces.find((x) => x.trace_id === t.trace_id);
      if (current && current !== t && current.revision < t.revision)
        Object.assign(current, t);
    }
    closeEditor();
    render();
  } catch (err) {
    $("problem").textContent = err.message;
  } finally {
    $("save").disabled = field.readOnly = false;
  }
};
$("body").onkeydown = (e) => {
  if ((e.metaKey || e.ctrlKey) && e.key === "Enter") $("form").requestSubmit();
  if (e.key === "Escape") $("cancel").click();
};

function heading(parent, t) {
  const line = node(parent, "div", null, "row titleLine");
  const h = node(line, "h2", title(t), "clip");
  h.title = title(t);
  const rename = button(
    line,
    "✎",
    () => {
      const input = node(line, "input");
      input.value = title(t);
      input.setAttribute("aria-label", "Trace title");
      input.placeholder = "Clear to restore original title";
      h.hidden = rename.hidden = true;
      const save = button(line, "Save", () => {
        const value = input.value.trim();
        if (value) localStorage.setItem(titleKey(t), value);
        else localStorage.removeItem(titleKey(t));
        if (editing?.trace_id === t.trace_id) edit(t);
        render();
      });
      const cancel = button(line, "Cancel", () => {
        input.remove();
        save.remove();
        cancel.remove();
        rename.hidden = h.hidden = false;
        rename.focus();
      });
      input.onkeydown = (e) => {
        if (e.isComposing) return;
        if (e.key === "Enter") save.click();
        if (e.key === "Escape") cancel.click();
      };
      input.focus();
      input.select();
    },
    "rename",
  );
  rename.title = "Rename trace in this browser";
  rename.setAttribute("aria-label", rename.title);
  h.ondblclick = () => rename.click();
}

// Codex sometimes stores a list of text blocks as the result string.
// Only unwrap all-text lists. Preserve the source for search and inspection.
function readable(s) {
  const value = s.content ?? "Content unavailable";
  if (s.role === "tool_result" && value.trimStart().startsWith("[")) {
    try {
      const blocks = JSON.parse(value);
      if (
        Array.isArray(blocks) &&
        blocks.length &&
        blocks.every(
          (b) =>
            ["input_text", "output_text", "text"].includes(b?.type) &&
            typeof b.text === "string",
        )
      )
        return blocks.map((b) => b.text).join("\n");
    } catch {
      /* Partial or plain-text result */
    }
  }
  return value;
}
function actionFor(s) {
  const raw = s.content?.trim() || "";
  if (s.role === "user") return ["Prompt", raw];
  if (s.role === "assistant") return ["Reply", raw];
  if (s.role === "tool_result")
    return [s.error ? "Error" : "Result", readable(s).trim()];
  if (s.role !== "tool_call") return [s.role, raw];
  let args;
  if (raw.startsWith("{"))
    try {
      args = JSON.parse(raw);
    } catch {}
  const wrapped =
    s.tool === "exec"
      ? raw
          .slice(0, 160)
          .match(
            /^(?:(?:let|const) \w+\s*=\s*)?(?:text\()?\s*(?:await )?tools\.([\w]+)\(/,
          )
      : null;
  const helper =
    s.tool === "exec" &&
    raw.match(/^await eval\(load\(["'][\w-]+["']\)\)\(\x60/);
  const name = wrapped?.[1] || s.tool || "tool";
  const detail =
    [
      args?.sql,
      args?.query,
      args?.cmd,
      args?.command,
      args?.path,
      args?.url,
    ].find((v) => typeof v === "string") ||
    (wrapped
      ? raw.slice(wrapped[0].length)
      : helper
        ? raw.slice(helper[0].length).replace(/`\)$/, "")
        : raw);
  const kind =
    /^(?:query|sql|search)$|__(?:query|search)$/i.test(name) ||
    typeof args?.sql === "string"
      ? "Query"
      : "Tool call";
  const prefix = name.replace(/^mcp__/, "").replaceAll("__", " / ");
  return [
    kind,
    prefix.toLowerCase() === kind.toLowerCase()
      ? detail
      : prefix + " · " + detail,
  ];
}
function usage(meta, t) {
  const total = t.total_tokens;
  const available = Number.isSafeInteger(total) && total >= 0;
  const item = node(meta, "span", "Total tokens ", "metric");
  node(item, "b", available ? total.toLocaleString("en-US") : "—");
  item.title = available
    ? "Total tokens reported by " +
      (names[t.agent] || t.agent) +
      " at last sync"
    : "Token usage unavailable for this trace";
  if (!available) item.setAttribute("aria-label", "Total tokens unavailable");
}
function stage(parent, t) {
  const b = button(
    parent,
    null,
    async () => {
      b.disabled = true;
      try {
        await patch(t, "stage", t.stage === "reviewed" ? "inbox" : "reviewed");
        paint();
      } catch (e) {
        $("notice").textContent = e.message;
      } finally {
        b.disabled = false;
      }
    },
    "stage",
  );
  function paint() {
    const done = t.stage === "reviewed";
    b.setAttribute("aria-pressed", String(done));
    b.title = done ? "Return to Inbox" : "Mark as reviewed";
    b.setAttribute("aria-label", b.title);
    b.replaceChildren();
    const check = node(b, "span", done ? "✓" : "", "tick");
    check.setAttribute("aria-hidden", "true");
    node(b, "span", done ? "Reviewed" : "Inbox");
  }
  paint();
}
function cell(parent, t, k) {
  if (k === "project") {
    const sel = node(parent, "select", null, "project");
    sel.setAttribute("aria-label", "Project");
    sel.add(new Option("—", "Unassigned"));
    for (const name of projects) sel.add(new Option(name, name));
    sel.value = t.project;
    sel.onchange = async () => {
      sel.disabled = true;
      try {
        await patch(t, "project", sel.value);
        render();
      } catch (e) {
        $("notice").textContent = e.message;
        sel.value = t.project;
        sel.disabled = false;
      }
    };
    return;
  }
  const label = t.notes || "+ Note";
  const b = button(
    parent,
    label,
    () => edit(t),
    "cell clip" + (t[k] ? "" : " empty"),
  );
  b.title = "Notes · " + label;
  b.setAttribute("aria-label", b.title);
}
function back(parent) {
  const b = button(parent, "← Sidebar", () => go("all", "", false));
  b.id = "back";
}
function catalog(d) {
  const wrap = node(d, "div", null, "page");
  back(wrap);
  node(wrap, "h1", "Schema");
  node(wrap, "p", "PostgreSQL / public", "muted");
  const row = node(wrap, "div", null, "relations");
  for (const r of schema) {
    const b = button(row, r.name, () => {
      relation = r.name;
      render();
    });
    b.setAttribute("aria-pressed", String(relation === r.name));
  }
  const r = schema.find((x) => x.name === relation);
  if (!r) {
    node(wrap, "p", "Schema unavailable");
    return;
  }
  node(
    wrap,
    "h2",
    r.name + " · " + r.kind + " · " + r.columns.length + " columns",
  );
  const table = node(wrap, "table"),
    tr = node(table, "tr");
  for (const h of ["Column", "Type", "Nullable", "Reference"])
    node(tr, "th", h);
  for (const c of r.columns) {
    const tr = node(table, "tr");
    node(tr, "td", c.name + (c.primary ? " (PK)" : ""));
    node(tr, "td", c.type);
    node(tr, "td", c.nullable ? "Yes" : "No");
    const ref = node(tr, "td");
    if (c.target)
      button(ref, c.target, () => {
        relation = c.target.split(".")[0];
        render();
      });
  }
}
function tableView(d, found, y) {
  const wrap = node(d, "div", null, "page");
  back(wrap);
  const line = node(wrap, "div", null, "row");
  node(line, "h1", project || person || labels[view]);
  node(line, "small", found.length + " / " + traces.length);
  if (!found.length) {
    node(wrap, "p", "No matching traces.", "muted");
    return;
  }
  const table = node(wrap, "div", null, "gridtable");
  const head = node(table, "div", null, "traceRow columnNames");
  const fields = ["trace", "project", "stage", "notes"];
  for (const f of fields) node(head, "span", f[0].toUpperCase() + f.slice(1));
  for (const t of found) {
    const r = node(table, "div", null, "traceRow");
    for (const f of fields) {
      if (f === "trace") {
        const b = button(
          r,
          null,
          () => {
            collapsed.delete("person:" + t.contributor);
            go(view, t.trace_id);
            document
              .querySelector(".run[aria-current=true]")
              ?.scrollIntoView({ block: "nearest" });
          },
          "openTrace",
        );
        pair(b, t);
        node(b, "span", title(t), "clip");
        if (groups.get(t.trace_id).at(-1)?.running)
          node(b, "span", "●", "live end").title = "Running at sync";
        else if (groups.get(t.trace_id).some((s) => s.error))
          node(b, "span", "!", "error end").title = "Reported error";
        b.title =
          title(t) +
          " · " +
          t.contributor +
          " / " +
          names[t.agent] +
          " · " +
          stamp(t.synced_at);
      } else if (f === "stage") stage(r, t);
      else cell(r, t, f);
    }
  }
  wrap.scrollTop = y;
}
function traceRow(parent, t) {
  const row = node(parent, "div", null, "navRun");
  const open = button(row, null, () => go("all", t.trace_id), "run");
  open.setAttribute("aria-current", String(t.trace_id === chosenId));
  pair(open, t);
  const name = title(t);
  node(open, "span", name, "clip");
  open.title = name + " · " + t.contributor + " / " + names[t.agent];
  const pin = button(
    row,
    null,
    async () => {
      pin.disabled = true;
      try {
        await patch(t, "pinned", !t.pinned_at);
        if (!t.pinned_at) collapsed.delete("person:" + t.contributor);
        redrawNav();
        if (t.pinned_at) $("pins").scrollTop = 0;
      } catch (e) {
        $("notice").textContent = e.message;
        pin.disabled = false;
      }
    },
    "pin",
  );
  pin.title = t.pinned_at ? "Unpin trace" : "Pin trace";
  pin.setAttribute("aria-label", pin.title + " · " + name.slice(0, 100));
  pin.setAttribute("aria-pressed", String(!!t.pinned_at));
  pin.innerHTML =
    '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M14 3l7 7-3 1-4 4-1 5-9-9 5-1 4-4z"/><path d="M8.5 15.5 3 21"/></svg>';
}
let redrawNav = () => {};
function render() {
  const previous = document.querySelector(".sequence");
  const previousTop = previous?.scrollTop;
  const previousOutput = document.querySelector(".output")?.scrollTop;
  const previousSelection = selected;
  const q = $("search").value.trim().toLowerCase();
  const matchesFilters = traces.filter(
    (t) =>
      !q ||
      [
        title(t),
        t.run_id,
        t.trace_id,
        t.model,
        t.contributor,
        t.notes,
        t.project,
      ].some((x) => x?.toLowerCase().includes(q)) ||
      groups
        .get(t.trace_id)
        .some((s) =>
          [s.content, s.tool, s.call_id, s.instance].some((x) =>
            x?.toLowerCase().includes(q),
          ),
        ),
  );
  const found = matchesFilters.filter(
    (t) =>
      (!project || t.project === project) &&
      (!person || t.contributor === person),
  );
  const chosen = matchesFilters.find((t) => t.trace_id === chosenId);
  const list = $("list"),
    d = $("detail"),
    y = d.querySelector(".page")?.scrollTop || 0;
  d.replaceChildren();
  for (const b of document.querySelectorAll("[data-view]"))
    b.setAttribute(
      "aria-current",
      String(!project && !person && view === b.dataset.view),
    );
  $("total").textContent = found.length;

  redrawNav = () => {
    const scroll = list.scrollTop,
      pins = $("pins"),
      offset = pins.scrollTop;
    list.replaceChildren();
    pins.replaceChildren();
    const pinned = matchesFilters
      .filter((t) => t.pinned_at)
      .sort((a, b) => Date.parse(b.pinned_at) - Date.parse(a.pinned_at));
    pins.hidden = !pinned.length;
    for (const t of pinned) traceRow(pins, t);
    pins.scrollTop = offset;
    const people = [...new Set(traces.map((t) => t.contributor))].sort();
    for (const [kind, names] of [
      ["person", people],
      ["project", projects],
    ]) {
      node(
        list,
        "div",
        kind === "person" ? "People" : "Projects",
        "folderGroup",
      );
      for (const name of names) {
        const human = kind === "person";
        const key = kind + ":" + name;
        const members = matchesFilters.filter(
          (t) => !t.pinned_at && (human ? t.contributor : t.project) === name,
        );
        const isOpen = !collapsed.has(key);
        const isFull = showAll.has(key);
        const heading = node(list, "div", null, "folderHead");
        const section = button(
          heading,
          null,
          () => {
            if (isOpen) collapsed.add(key);
            else collapsed.delete(key);
            redrawNav();
            list
              .querySelectorAll(".folder")
              [index].focus({ preventScroll: true });
          },
          "folder",
        );
        const index = list.querySelectorAll(".folder").length - 1;
        section.setAttribute("aria-expanded", String(isOpen));
        section.setAttribute("aria-label", name);
        heading.dataset.kind = kind;
        const svg = document.createElementNS(
          "http://www.w3.org/2000/svg",
          "svg",
        );
        svg.setAttribute("viewBox", "0 0 24 24");
        svg.setAttribute("aria-hidden", "true");
        const path = document.createElementNS(svg.namespaceURI, "path");
        path.setAttribute(
          "d",
          "M2 7V5a1 1 0 0 1 1-1h6l3 3h9a1 1 0 0 1 1 1v10a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V7Z",
        );
        svg.append(path);
        section.append(svg);
        if (human) avatar(section, null, name);
        node(section, "span", name, "clip");
        const filter = button(
          heading,
          null,
          () => {
            person = human && person !== name ? name : "";
            project = !human && project !== name ? name : "";
            go("all");
          },
          "filterFolder",
        );
        filter.title = "Filter by " + name + (human ? " traces" : " project");
        filter.setAttribute("aria-label", filter.title);
        filter.setAttribute(
          "aria-pressed",
          String((human ? person : project) === name),
        );
        filter.innerHTML =
          '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3 5h18l-7 8v5l-4 2v-7z"/></svg>';
        if (!isOpen) continue;
        for (const t of isFull ? members : members.slice(0, 5))
          traceRow(list, t);
        if (members.length > 5) {
          const toggle = button(
            list,
            isFull ? "Show less" : "Show more",
            () => {
              if (isFull) showAll.delete(key);
              else showAll.add(key);
              redrawNav();
              const h = list.querySelectorAll(".folder")[index];
              h.focus({ preventScroll: true });
              if (isFull) h.scrollIntoView({ block: "nearest" });
            },
            "showMore",
          );
          toggle.setAttribute("aria-expanded", String(isFull));
          toggle.title = name + " · " + members.length + " traces";
        }
      }
    }
    list.scrollTop = scroll;
  };
  redrawNav();

  if (view === "schema") return catalog(d);
  if (!chosen) return tableView(d, found, y);
  const t = chosen,
    spans = groups.get(t.trace_id),
    { rows, min, max } = layout(spans);
  const head = node(d, "div", null, "pad");
  const bar = node(head, "div", null, "row");
  const returnButton = button(bar, "← " + labels[view], () =>
    go(view, "", true),
  );
  returnButton.id = "return";
  const review = node(bar, "div", null, "review end");
  cell(review, t, "project");
  stage(review, t);
  cell(review, t, "notes");
  const note = review.querySelector(".cell");
  if (t.notes) note.textContent = "Notes";
  const toggle = node(bar, "button", "Expand all");
  toggle.id = "expand";
  heading(head, t);
  const meta = node(head, "div", null, "row facts");
  pair(meta, t);
  const model = node(
    meta,
    "span",
    t.model || names[t.agent] || "Unknown model",
    "clip model",
  );
  model.title = [
    t.contributor,
    names[t.agent],
    t.model,
    t.run_id,
    "Synced " + stamp(t.synced_at),
  ]
    .filter(Boolean)
    .join(" · ");
  node(
    meta,
    "span",
    spans.length + (spans.length === 1 ? " span" : " spans"),
    "count",
  );
  if (max > min)
    node(meta, "span", duration(max - min), "length").title =
      "First to last recorded span";
  usage(meta, t);
  const link = node(meta, "a", "↗", "end");
  link.href = "#" + t.trace_id;
  link.title = "Trace link · " + t.run_id;
  link.setAttribute("aria-label", "Trace link");
  const columns = node(d, "div", null, "columns");
  for (const [label, cls] of [
    ["#", ""],
    ["Local time", "clock"],
    ["Action", ""],
    ["Timeline", "axis"],
    ["Elapsed", "duration"],
  ])
    node(columns, "span", label, cls);
  const seq = node(d, "div", null, "sequence"),
    inspector = node(d, "section", null, "inspector");
  seq.dataset.trace = t.trace_id;
  inspector.setAttribute("aria-label", "Span detail");
  const matches = rows.findIndex(
    (r) => q && r.s.content?.toLowerCase().includes(q),
  );
  if (t.trace_id !== active) {
    active = t.trace_id;
    selected = Math.max(
      0,
      spans.findIndex((s) => s.error),
    );
    expanded = false;
  }
  if (matches >= 0) selected = matches;
  if (selected >= rows.length) selected = 0;
  function identify(row) {
    const { s, peer } = row;
    const source =
      s.role === "tool_result" && peer !== undefined ? spans[peer] : s;
    const human = s.role === "user";
    const agent = human ? null : source.agent || s.agent || t.agent;
    const instance = source.instance || s.instance;
    // Unclaimed input may include client-generated context. The photo
    // identifies the contributor of the trace, not a verified author.
    const person = human && s.own_input !== false ? t.contributor : null;
    return {
      agent,
      person,
      instance,
      label: human
        ? person && !s.own_input
          ? "Trace shared by " + person
          : person || "User"
        : names[agent] + (instance ? " / " + instance : ""),
    };
  }
  function reveal(el) {
    const outer = seq.getBoundingClientRect(),
      inner = el.getBoundingClientRect();
    if (inner.top < outer.top || inner.bottom > outer.bottom)
      seq.scrollTop +=
        inner.top - outer.top - (outer.height - inner.height) / 2;
  }
  function inspect(i, scroll = true) {
    selected = i;
    const row = rows[i],
      { s, peer } = row,
      { agent, person, label } = identify(row);
    for (const [j, r] of rows.entries())
      r.el.setAttribute("aria-current", String(j === i));
    inspector.replaceChildren();
    const top = node(inspector, "div", null, "row inspectHead");
    node(top, "small", "#" + s.turn);
    avatar(top, agent, person, label);
    const [kind] = actionFor(s);
    actionLabel(
      top,
      kind,
      kind + (s.tool ? " · " + s.tool : ""),
      s.error ? "error clip" : "clip",
    ).title = s.tool || kind;
    node(top, "span", label, "actor clip").title = label;
    if (s.role.startsWith("tool")) {
      if (s.role === "tool_result" && !s.error)
        node(
          top,
          "small",
          s.error === false ? "Success" : "Status unknown",
          "status",
        );
      if (s.running && i === rows.length - 1)
        node(top, "span", "Running at sync", "live");
      if (row.elapsed != null) node(top, "small", duration(row.elapsed));
      if (peer !== undefined) {
        const jump = node(
          top,
          "button",
          (i > peer ? "Call" : "Result") + " #" + spans[peer].turn,
          "jump",
        );
        jump.onclick = () => {
          inspect(peer);
          rows[peer].el.focus({ preventScroll: true });
        };
      }
    }
    const recorded = node(
      top,
      "small",
      Number.isFinite(Date.parse(s.timestamp))
        ? new Date(s.timestamp).toLocaleString("en-GB", {
            fractionalSecondDigits: 3,
            year: "numeric",
            month: "short",
            day: "numeric",
            hour: "2-digit",
            minute: "2-digit",
            second: "2-digit",
          })
        : s.timestamp || "Time unknown",
      "end",
    );
    recorded.title = s.timestamp || "";
    const output = node(inspector, "div", null, "output");
    output.tabIndex = 0;
    if (s.call_id) recorded.title += " · " + s.call_id;
    const content = node(output, "div");
    const pretty = readable(s);
    if (pretty !== s.content && s.content != null) {
      let raw = !!(
        q &&
        !pretty.toLowerCase().includes(q) &&
        s.content.toLowerCase().includes(q)
      );
      const toggle = button(
        top,
        null,
        () => {
          raw = !raw;
          paint();
          output.scrollTop = 0;
        },
        "raw",
      );
      function paint() {
        toggle.textContent = raw ? "Text" : "Raw";
        content.replaceChildren();
        markText(content, raw ? s.content : pretty, q);
      }
      paint();
    } else markText(content, pretty, q);
    if (s.call_id) {
      const info = node(output, "details", null, "muted call");
      node(info, "summary", "Call ID");
      node(info, "code", s.call_id);
    }
    if (scroll) reveal(row.el);
  }
  function expand(all) {
    expanded = all;
    toggle.textContent = all ? "Collapse all" : "Expand all";
    inspector.hidden = all;
    for (const r of rows) {
      r.body?.remove();
      if (all) {
        r.body = document.createElement("pre");
        r.body.className = "inline";
        if (r.s.call_id)
          node(r.body, "div", "call_id  " + r.s.call_id, "muted");
        markText(
          node(r.body, "span"),
          q ? (r.s.content ?? "") : readable(r.s),
          q,
        );
        r.el.after(r.body);
      }
    }
  }
  toggle.onclick = () => {
    expand(!expanded);
    rows[selected].el.scrollIntoView({ block: "nearest" });
  };
  for (const [i, r] of rows.entries()) {
    const { s, ms, peer } = r,
      { agent, person, instance, label } = identify(r);
    const b = (r.el = node(
      seq,
      "button",
      null,
      "entry" + (s.error ? " failed" : ""),
    ));
    node(b, "span", String(s.turn).padStart(2, "0"), "index");
    node(
      b,
      "time",
      Number.isFinite(ms)
        ? new Date(ms).toTimeString().slice(0, 8) +
            "." +
            String(ms % 1000).padStart(3, "0")
        : "—",
    );
    const desc = node(b, "span", null, "desc");
    const [role, preview] = actionFor(s);
    b.dataset.role = s.role;
    avatar(desc, agent, person, label);
    const text = actionLabel(desc, role, role, "kind clip");
    if (instance) node(desc, "span", instance, "instance clip").title = label;
    const rail = node(desc, "span", null, "rail");
    for (const lane of r.lanes) node(rail, "i", null, lane);
    if (s.running && i === rows.length - 1)
      node(desc, "span", "Running at sync", "live");
    const action =
      s.role === "tool_call"
        ? "called"
        : s.role === "tool_result"
          ? "result from"
          : "";
    b.title = [role, label, action, s.tool, s.call_id, s.timestamp]
      .filter(Boolean)
      .join(" · ");
    b.setAttribute(
      "aria-label",
      s.turn +
        " " +
        b.title +
        (s.error ? " error" : "") +
        " " +
        (s.content || "").slice(0, 90),
    );
    text.title = b.title;
    node(
      desc,
      "span",
      preview.slice(0, 500).replace(/\s+/g, " "),
      "clip preview",
    );
    const track = node(b, "span", null, "track");
    if (Number.isFinite(ms) && max > min) {
      const bar = node(track, "i");
      bar.style.left =
        "min(" + (100 * (ms - min)) / (max - min) + "%, calc(100% - 2px))";
      if (peer > i && r.elapsed != null)
        bar.style.width = (100 * r.elapsed) / (max - min) + "%";
    }
    node(
      b,
      "span",
      peer > i && r.elapsed != null ? duration(r.elapsed) : "",
      "duration",
    );
    b.onclick = () => {
      if (expanded) expand(false);
      inspect(i);
    };
    b.onkeydown = (e) => {
      if (["ArrowDown", "ArrowUp"].includes(e.key)) {
        e.preventDefault();
        const next = i + (e.key === "ArrowDown" ? 1 : -1);
        if (rows[next]) {
          rows[next].el.focus();
          inspect(next);
        }
      }
    };
  }
  expand(expanded);
  inspect(selected);
  requestAnimationFrame(() => {
    if (!seq.isConnected) return;
    if (
      previous?.dataset.trace === t.trace_id &&
      previousSelection === selected
    ) {
      seq.scrollTop = previousTop;
      const output = inspector.querySelector(".output");
      if (output && previousOutput) output.scrollTop = previousOutput;
    } else reveal(rows[selected].el);
  });
}
async function refresh() {
  $("refresh").disabled = true;
  try {
    const r = await fetch("/snapshot");
    if (!r.ok) throw Error("Workspace unavailable.");
    const data = await r.json();
    const avatars = await fetch("/avatars");
    photos = avatars.ok ? (await avatars.json()) || {} : {};
    projects = data.projects;
    traces = data.traces;
    // The snapshot duplicates span content in the full transcript. Release that copy.
    for (const t of traces) delete t.transcript;
    for (const t of traces)
      if (!projects.includes(t.project)) t.project = "Unassigned";
    groups = new Map();
    for (const s of data.spans) {
      if (!groups.has(s.trace_id)) groups.set(s.trace_id, []);
      groups.get(s.trace_id).push(s);
    }
    for (const t of traces) {
      const last = groups
        .get(t.trace_id)
        ?.findLast((s) => Number.isFinite(Date.parse(s.timestamp)));
      t.activity = Date.parse(last?.timestamp || t.synced_at) || 0;
    }
    traces.sort((a, b) => b.activity - a.activity);
    const catalogResponse = await fetch("/schema");
    schema = catalogResponse.ok ? await catalogResponse.json() : [];
    $("viewer").textContent = "";
    $("notice").textContent = "";
    $("panel").hidden = false;
    if (!$("panel").dataset.ready) route();
    $("panel").dataset.ready = "1";
    render();
  } catch (e) {
    $("notice").textContent = e.message;
  } finally {
    $("refresh").disabled = false;
  }
}
$("refresh").onclick = refresh;
refresh();
$("filters").oninput = render;
window.onhashchange = () => {
  route();
  render();
};
