"use strict";
const $ = (s) => document.querySelector(s);
const el = (name, text, cls) => {
  const node = document.createElement(name);
  if (text != null) node.textContent = text;
  if (cls) node.className = cls;
  return node;
};
function button(text, fn, cls) {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = fn;
  return b;
}
const systemDark = window.matchMedia("(prefers-color-scheme: dark)");
let preferredMode, workspaceAppearance;
try {
  preferredMode = localStorage.getItem("commons.appearance");
} catch {}
function applyMode() {
  const dark = preferredMode
    ? preferredMode === "dark"
    : Boolean(workspaceAppearance || systemDark.matches);
  document.documentElement.dataset.mode = dark ? "dark" : "light";
  if (!$("#appearance")) return;
  $("#appearance").title = $("#appearance span").textContent = dark
    ? "Light mode"
    : "Dark mode";
}
$("#appearance").onclick = () => {
  preferredMode =
    document.documentElement.dataset.mode === "dark" ? "light" : "dark";
  try {
    localStorage.setItem("commons.appearance", preferredMode);
  } catch {}
  applyMode();
};
systemDark.addEventListener("change", applyMode);
applyMode();

let timer;
function notice(msg) {
  const a = $("[role=alert]");
  a.textContent = msg;
  a.hidden = false;
  clearTimeout(timer);
  timer = setTimeout(() => (a.hidden = true), 4000);
}
window.onunhandledrejection = (e) => notice(e.reason.message);
let kind = "trace",
  offset = 0,
  current,
  config,
  me,
  epoch = 0,
  listEpoch = 0;
async function api(path, data) {
  if (!data && /^(objects|search|links)([/?]|$)/.test(path))
    path += (path.includes("?") ? "&" : "?") + "participants=1";
  const res = await fetch("/" + path, {
    method: data ? "POST" : "GET",
    headers: {
      "X-Engine-UI": "1",
      "Content-Type": "application/json",
    },
    body: data && JSON.stringify(data),
  });
  const value = await res.json();
  if (!res.ok) throw Error(value.detail || "Request failed");
  return value;
}
const icons = {
  trace: "≋",
  background: "◴",
  span: "↳",
  note: "▤",
  source: "↗",
  entity: "◎",
  task: "☑",
  event: "◷",
  theme: "#",
  inbox: "▱",
  users: "♙",
  overlay: "◇",
  schema: "▦",
  links: "⌘",
};
const cap = (k) => k.charAt(0).toUpperCase() + k.slice(1);
const label = (k) =>
  ({
    entity: "Entities",
    users: "Users",
    overlay: "Overlay",
    schema: "Schema",
    links: "Connections",
    background: "Background jobs",
    inbox: "Inbox",
    search: "Search",
  })[k] || cap(k) + "s";
function renderBrand({ name, icon }) {
  const brand = $("#brand");
  const label = name || "Commons";
  brand.replaceChildren(el("span", label));
  brand.title = label;
  if (typeof icon?.path !== "string" || !icon.path.trim()) return;
  const box = icon.viewBox;
  if (
    !Array.isArray(box) ||
    box.length !== 4 ||
    !box.every(Number.isFinite) ||
    box[2] <= 0 ||
    box[3] <= 0
  )
    return;
  // Accept path geometry only. Never inject overlay markup or fetch a logo URL.
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", box.join(" "));
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", icon.path);
  path.setAttribute("fill", "currentColor");
  path.setAttribute("fill-rule", "evenodd");
  svg.append(path);
  brand.prepend(svg);
}
function applyWorkspace(config) {
  document.title = config.workspace || config.name || "Commons Engine";
  const palette = config.appearance;
  if (!palette) return;
  const tokens = {
    background: ["rail"],
    surface: ["canvas"],
    raised: ["block", "expanded"],
    hover: ["hover"],
    selected: ["active", "agent-bg"],
    border: ["edge", "input", "line"],
    foreground: ["ink"],
    secondary: ["nav"],
    muted: ["muted"],
    accent: ["accent", "agent"],
  };
  const style = document.body.style;
  for (const [key, names] of Object.entries(tokens)) {
    const color = palette[key];
    if (typeof color !== "string" || !/^#[0-9a-f]{6}$/i.test(color)) continue;
    for (const name of names) style.setProperty("--workspace-" + name, color);
  }
  if (palette.font === "mono") document.body.classList.add("monospace");
  workspaceAppearance = palette;
  applyMode();
}
// Optional trusted workspace code. No UI files load on a standard installation.
let ui = {};
let pageController, panelController, pageSearch;
// Resolve identities inside this workspace only. Aliases affect presentation,
// never credentials, stored actors or permissions.
const directory = new Map(), portraits = new Map();
function indexUsers(users) {
  directory.clear();
  for (const user of users) {
    directory.set(user.id, user);
    directory.set(user.name, user);
  }
}
function identity(ref) {
  const user = directory.get(ref);
  const key = user?.name || ref;
  const aliases = ui.avatarAliases || {};
  return (Object.hasOwn(aliases, key) && directory.get(aliases[key])) || user;
}
const displayName = (user) => user.profile?.display_name || user.name;

async function portrait(user) {
  const profile = user.profile || {};
  let image = profile.avatar_image || profile.source?.avatar_image;
  if (!image && me.role === "owner") {
    const file = profile.imported_files?.find(f =>
      f.state === "complete" && f.metadata?.title === "Historical profile image" &&
      Number(f.metadata.size_bytes) <= 3000000);
    if (file) image = (await api("artifacts/" + file.id)).content_base64;
  }
  if (typeof image !== "string" || image.length > 4000000 ||
      !/^(iVBOR|\/9j\/|UklGR)/.test(image)) return;
  const bytes = Uint8Array.from(atob(image), c => c.charCodeAt(0));
  const bitmap = await createImageBitmap(new Blob([bytes]));
  const size = Math.min(bitmap.width, bitmap.height);
  const canvas = el("canvas");
  canvas.width = canvas.height = 64;
  canvas.getContext("2d").drawImage(bitmap, (bitmap.width-size)/2,
    (bitmap.height-size)/2, size, size, 0, 0, 64, 64);
  bitmap.close();
  return canvas;
}
function face(user, role) {
  const name = displayName(user);
  const initials = name.trim().split(/\s+/).slice(0, 2).map(s => s[0]).join("").toUpperCase();
  const node = el("span", initials, "face");
  node.dataset.kind = user.kind;
  node.title = [name, user.kind, role].filter(Boolean).join(" · ");
  node.setAttribute("role", "img");
  node.setAttribute("aria-label", node.title);
  if (!portraits.has(user.id))
    portraits.set(user.id, portrait(user).catch(() => null));
  portraits.get(user.id).then(source => {
    if (!source) return;
    const canvas = source.cloneNode();
    canvas.getContext("2d").drawImage(source, 0, 0);
    node.replaceChildren(canvas);
  });
  return node;
}
function agentIdentity(name) {
  if (!name) return;
  const user = identity(name);
  return user?.kind === "agent" ? user : { id: "agent:" + name, name, kind: "agent" };
}
function participants(record) {
  const found = new Map();
  function add(ref, role) {
    const user = role === "agent" ? agentIdentity(ref) : identity(ref);
    if (!user) return;
    if (role && ui.serviceAccounts?.includes(user.name)) return;
    if (!found.has(user.id)) found.set(user.id, {user, role});
  }
  if (record.kind === "user") add(record.id);
  for (const [key, type] of Object.entries(config.types[record.kind] || {}))
    if (type === "user") add(record.fields?.[key], words(key.replace(/(_object)?_id$/, "")));
  if (record.kind === "message") {
    const {sender, recipients} = record.fields || {};
    add(sender?.user_id, "sender");
    if (Array.isArray(recipients))
      for (const person of recipients) add(person?.user_id, "recipient");
  }
  for (const {ref, role} of record.participants || []) add(ref, role);
  add(record.created_by, "creator");
  add(record.updated_by, "editor");
  add(record.contributor, "contributor");
  add(record.agent, "agent");
  return [...found.values()].sort((a,b) =>
    Number(b.user.kind === "human") - Number(a.user.kind === "human"));
}
function avatars(record, limit = 3) {
  const stack = el("span", null, "faces");
  const people = participants(record);
  for (const {user, role} of people.slice(0, limit)) stack.append(face(user, role));
  if (people.length > limit) {
    const more = el("span", "+" + (people.length - limit), "face");
    more.title = people.slice(limit).map(({user}) => displayName(user)).join(", ");
    more.setAttribute("aria-label", more.title);
    stack.append(more);
  }
  return stack;
}

function context(signal) {
  return {
    api,
    config,
    me,
    signal,
    avatars,
    open: navigate,
    go,
    refresh: list,
    notify: notice,
  };
}
function go(next) {
  kind = next;
  offset = 0;
  $("#find input").value = "";
  $("nav").classList.remove("open");
  closePanel();
  return list();
}
function fallback(error) {
  console.warn("Workspace UI", error);
  notice("Using the default view. Open /?base=1 to skip workspace UI.");
}
async function loadUI() {
  if (!config.ui || new URLSearchParams(location.search).get("base") === "1")
    return;
  const links = [];
  const asset = (name, ext) => {
    if (
      typeof name !== "string" ||
      !/^[\w-]+(?:[.-][\w-]+)*$/.test(name) ||
      !name.endsWith(ext)
    )
      throw Error("Invalid UI filename");
    return "/ui/" + name;
  };
  try {
    const { entry, styles = [] } = config.ui;
    await Promise.all(
      styles.map(
        (name) =>
          new Promise((resolve, reject) => {
            const link = el("link");
            link.rel = "stylesheet";
            link.dataset.overlayStyle = "";
            link.href = asset(name, ".css");
            link.onload = resolve;
            link.onerror = () => reject(Error("Stylesheet unavailable"));
            links.push(link);
            document.head.append(link);
          }),
      ),
    );
    if (entry) {
      const mod = await import(asset(entry, ".js"));
      if (!mod.default || typeof mod.default !== "object")
        throw Error("Expected a default UI export");
      ui = mod.default;
    }
  } catch (error) {
    links.forEach((link) => link.remove());
    fallback(error);
  }
}
// Build off-screen. A slow render must never replace the next page.
async function mount(hook, target, signal, props = {}) {
  if (!hook) return false;
  const root = el("div");
  try {
    await hook({ ...context(signal), root, ...props });
    if (signal.aborted) return false;
    if (!root.hasChildNodes()) throw Error("Empty UI view");
    target.replaceChildren(root);
    return true;
  } catch (error) {
    if (!signal.aborted) fallback(error);
    return false;
  }
}

async function start() {
  me = await api("me");
  config = await api("overlay");
  applyWorkspace(config);
  await loadUI();
  indexUsers(await api("users"));
  if (ui.app) {
    const shell = $("main");
    if (await mount(ui.app, shell, new AbortController().signal)) {
      document.querySelector('link[href="/engine.css"]').disabled = true;
      shell.classList.add("workspace-app");
      return;
    }
    document
      .querySelectorAll("link[data-overlay-style]")
      .forEach((link) => link.remove());
    ui = {};
  }
  window.onhashchange = follow;
  window.onkeydown = (e) => {
    if (e.key === "Escape" && !$("aside").hidden) closePanel();
  };
  renderBrand(config);
  if (me.scope === "read") {
    const status = el("span", "Read only");
    status.style.cssText = "font-size:12px;color:var(--muted);padding:8px 10px";
    $("#types").after(status);
  }
  document.body.style.setProperty("--brand-color", config.theme);
  $("#types").replaceChildren();
  const items = [
    "inbox",
    ...Object.keys(config.types),
    "links",
    "users",
    "schema",
  ];
  for (const k of items) {
    if (k === "links" || k === "users") $("#types").append(el("hr"));
    const b = button("", () => go(k));
    b.title = label(k);
    b.setAttribute("aria-label", label(k));
    b.append(el("i", icons[k] || "•"), el("span", label(k)));
    b.dataset.kind = k;
    $("#types").append(b);
  }
  if (
    await mount(ui.navigation, $("nav"), new AbortController().signal, {
      items: items.map((key) => ({ key, label: label(key) })),
    })
  )
    $("nav").classList.remove("rail");
  if (location.hash === "#overlay") kind = "overlay";
  if (location.hash.startsWith("#schema/")) kind = "schema";
  await list();
  window.addEventListener("focus", refreshActivity);
  setInterval(refreshActivity, 30000);
  if (kind !== "schema" && kind !== "overlay") follow();
}
function pager(node, start, count, go, more = count === 50) {
  node.replaceChildren();
  if (start)
    node.append(button("← Previous", () => go(Math.max(0, start - 50))));
  if (start || more)
    node.append(el("small", count ? start + 1 + "–" + (start + count) : "End"));
  if (more) node.append(button("Next →", () => go(start + 50)));
}
function pretty(v) {
  return el("pre", typeof v === "string" ? v : JSON.stringify(v, null, 2));
}
function row(user, text, meta, fn) {
  const b = button("", fn, "row");
  b.append(face(identity(user.id)), el("span", text));
  for (const m of meta) if (m) b.append(el("small", m));
  return b;
}
function setRail(collapsed) {
  $("nav").classList.toggle("rail", collapsed);
  const b = $("#collapse");
  b.textContent = collapsed ? "›" : "‹";
  b.title = collapsed ? "Expand navigation" : "Collapse navigation";
  b.setAttribute("aria-label", b.title);
  b.setAttribute("aria-expanded", String(!collapsed));
}
setRail(false);
try {
  setRail(localStorage.getItem("commons.rail") === "1");
} catch {}
$("#collapse").onclick = () => {
  const collapsed = !$("nav").classList.contains("rail");
  setRail(collapsed);
  try {
    localStorage.setItem("commons.rail", collapsed ? "1" : "0");
  } catch {}
};
const words = (s) => cap(String(s).replaceAll("_", " "));
function badge(k) {
  const tag = el(
    "b",
    (icons[k] || "·") + " " + k.slice(0, 3).toUpperCase(),
    "badge",
  );
  tag.dataset.type = k;
  tag.title = words(k);
  tag.setAttribute("aria-label", tag.title);
  return tag;
}
async function copyValue(value, message) {
  try {
    await navigator.clipboard.writeText(value);
    notice(message);
  } catch {
    notice("Could not copy. " + value);
  }
}
function identifier(id) {
  const b = button(
    "ID: " + id.slice(0, 5),
    () => copyValue(id, "Full ID copied"),
    "identifier",
  );
  b.title = "Copy full ID " + id;
  b.setAttribute("aria-label", b.title);
  return b;
}
function recordLink(r, title) {
  const link = el("a", title, "record");
  link.href =
    "#" + r.id + (r.event_id ? "/" + encodeURIComponent(r.event_id) : "");
  link.title = title;
  return link;
}
function detailLink(id) {
  const link = recordLink({ id }, "ID: " + id.slice(0, 5));
  link.className = "identifier";
  // Keep the full-ID shortcut on the current record and native link actions elsewhere.
  if (link.hash === location.hash) {
    link.title = "Copy full ID " + id;
    link.onclick = (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      copyValue(id, "Full ID copied");
    };
  } else {
    link.title = "Open record " + id;
  }
  link.setAttribute("aria-label", link.title);
  return link;
}
function objectRow(o) {
  const line = el("div", null, "row object");
  line.dataset.id = o.id;
  line.classList.toggle("selected", current?.id === o.id);
  const a = recordLink(o, o.source_title || o.title);
  if (
    o.description &&
    !(
      o.kind === "trace" &&
      /^A captured codex conversation titled /i.test(o.description)
    )
  )
    a.append(el("em", "  " + o.description));
  line.append(badge(o.kind), identifier(o.id), avatars(o), a);
  for (const value of [
    (identity(o.agent) ? null : o.agent) || o.fields?.status,
    o.synced_at && new Date(o.synced_at).toLocaleDateString(),
  ]) {
    if (value) line.append(el("small", value));
  }
  return line;
}
function disclosure(name) {
  const box = el("details", null, "fold");
  const head = el("summary");
  head.append(el("span", name));
  box.append(head);
  return box;
}
function fileView(a, current = false, locator) {
  const box = disclosure(
    a.metadata?.title || a.metadata?.name || words(a.kind),
  );
  box
    .querySelector("summary")
    .append(
      el(
        "small",
        current
          ? "Current capture"
          : [a.metadata?.media_type, a.state].filter(Boolean).join(" · "),
      ),
    );
  box.querySelector("summary").prepend(avatars(a));
  const content = el("div");
  box.append(content);
  let url;
  box.ontoggle = async () => {
    if (url) URL.revokeObjectURL(url);
    content.replaceChildren();
    if (!box.open) return;
    content.textContent = "Loading…";
    try {
      const file = await api("artifacts/" + a.id);
      if (!box.open || !box.isConnected) return;
      content.replaceChildren(identifier(a.id));
      if (locator) content.append(pretty(locator));
      if (file.content_base64 == null) {
        content.append(el("p", "No file content available."));
        return;
      }
      const data = Uint8Array.from(atob(file.content_base64), (x) =>
        x.charCodeAt(0),
      );
      const link = el("a", "Download", "download");
      link.download = file.metadata.name || file.metadata.title || file.id;
      link.href = url = URL.createObjectURL(new Blob([data]));
      content.append(link);
      if (
        /^text\/|^application\/(json|xml)/.test(file.metadata.media_type) ||
        file.kind === "source_text"
      )
        content.append(pretty(new TextDecoder().decode(data)));
    } catch (e) {
      content.textContent = e.message;
    }
  };
  return box;
}
function endpoint(l, side) {
  const ref = l[side + "_ref"],
    meta = l[side + "_label"];
  const kind = ref.kind === "span" ? "span" : meta?.kind || ref.kind;
  const title = meta?.title || words(kind);
  return { ref, kind, title, id: ref.id, participants: meta?.participants };
}
function destination({ ref, kind, title }) {
  if (kind === "artifact")
    return button(
      title,
      () => {
        const box = fileView(
          { id: ref.id, metadata: { title } },
          false,
          ref.locator,
        );
        panel("Evidence");
        $("article").append(box);
        box.open = true;
      },
      "record",
    );
  if (kind === "user")
    return button(
      title,
      async () => {
        const user = (await api("users")).find((x) => x.id === ref.id);
        if (user) openMember(user);
      },
      "record",
    );
  return recordLink(ref, title);
}
function connectionRow(l, side, showRelation = true) {
  const point = endpoint(l, side);
  const { ref, kind, title } = point;
  const line = el("div", null, "row object");
  line.append(
    badge(kind),
    identifier(ref.id),
    avatars(point),
    destination({ ref, kind, title }),
  );
  if (showRelation)
    line.append(el("small", (side === "to" ? "→ " : "← ") + words(l.relation)));
  if (l.explanation) {
    const box = el("div"),
      more = el("p", l.explanation, "explanation");
    more.hidden = true;
    const b = button("ⓘ", () => {
      more.hidden = !more.hidden;
      b.setAttribute("aria-expanded", String(!more.hidden));
    });
    b.title = "Connection details";
    line.append(b);
    box.append(line, more);
    return box;
  }
  return line;
}
function connections(o) {
  const wrap = el("div", null, "connections");
  const head = el("div", null, "group");
  head.append(el("h3", "Connections · " + o.links.length));
  wrap.append(head);
  if (!o.links.length) return wrap;
  const graph = el("div", null, "graph");
  const edges = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  edges.setAttribute("viewBox", "0 0 100 100");
  edges.setAttribute("preserveAspectRatio", "none");
  edges.setAttribute("aria-hidden", "true");
  const center = el("strong", o.title);
  center.title = o.title;
  center.prepend(avatars(o, 2));
  graph.append(edges, center);
  const items = el("div");
  const nodes = new Map();
  for (const l of o.links) {
    const side = l.from_ref.id === o.id ? "to" : "from";
    const point = endpoint(l, side);
    items.append(connectionRow(l, side));
    const key = JSON.stringify([point.kind, point.ref.id, point.ref.event_id]);
    if (!nodes.has(key)) nodes.set(key, point);
  }
  // Keep node titles readable on dense maps. The list includes all links.
  const points = Array.from(nodes.values());
  const pages = el("div", null, "map-pages");
  function draw(start) {
    const page = points.slice(start, start + 12);
    graph.replaceChildren(edges, center);
    edges.replaceChildren();
    graph.style.height = Math.max(185, Math.ceil(page.length / 2) * 60) + "px";
    for (const [i, point] of page.entries()) {
      const right = i % 2,
        count = right
          ? Math.floor(page.length / 2)
          : Math.ceil(page.length / 2);
      const x = right ? 84 : 16,
        y = ((Math.floor(i / 2) + 0.5) * 100) / count;
      const line = document.createElementNS(edges.namespaceURI, "line");
      for (const [k, v] of Object.entries({ x1: 50, y1: 50, x2: x, y2: y }))
        line.setAttribute(k, v);
      edges.append(line);
      const node = destination(point);
      node.prepend(badge(point.kind), avatars(point, 2));
      node.style.left = x + "%";
      node.style.top = y + "%";
      node.title = point.title;
      graph.append(node);
    }
    if (points.length > 12) {
      const prev = button("‹", () => draw(start - 12)),
        next = button("›", () => draw(start + 12));
      prev.title = "Previous nodes";
      next.title = "Next nodes";
      prev.disabled = start === 0;
      next.disabled = start + 12 >= points.length;
      pages.replaceChildren(
        prev,
        el(
          "small",
          start + 1 + "–" + (start + page.length) + " of " + points.length,
        ),
        next,
      );
    }
  }
  draw(0);
  const toggle = button("Hide map", () => {
    pages.hidden = graph.hidden = !graph.hidden;
    toggle.textContent = graph.hidden ? "Show map" : "Hide map";
  });
  head.append(pages, toggle);
  wrap.append(graph);
  wrap.append(items);
  return wrap;
}
function detailsPage(o, target) {
  const bar = el("div", null, "group");
  bar.append(badge(o.kind), detailLink(o.id));
  if (o.fields.review_state)
    bar.append(el("small", words(o.fields.review_state)));
  if (me.scope === "write") bar.append(button("Edit", () => edit(o)));
  target.append(bar);
  const facts = el("dl");
  const current = o.fields.current_artifact_id;
  const labels = {
    source_kind: "Format",
    canonical_uri: "URL",
    published_at: "Published",
    original_language: "Language",
    original_media_type: "Media",
  };
  const extra = disclosure("More details"),
    other = el("dl");
  for (const key of new Set([
    "source_kind",
    "canonical_uri",
    "byline",
    "publisher",
    "published_at",
    ...Object.keys(o.fields),
  ])) {
    const v = o.fields[key];
    if (
      v == null ||
      v === "" ||
      ["review_state", "current_artifact_id"].includes(key)
    )
      continue;
    const value = el("dd");
    if (config.types[o.kind]?.[key] === "user" && identity(v)) {
      value.append(face(identity(v)), " " + displayName(identity(v)));
    } else if (typeof v === "string" && /^https?:\/\//i.test(v)) {
      const a = el("a", v);
      a.href = v;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      value.append(a);
    } else if (typeof v === "object") value.append(pretty(v));
    else if (["source_kind", "status", "priority"].includes(key))
      value.textContent = words(v);
    else
      value.textContent =
        key === "published_at" && /^\d{4}-\d\d-\d\dT/.test(v)
          ? v.slice(0, 10)
          : String(v);
    value.title = String(v);
    const dest =
      typeof v === "object" || /precision|^original_|_id$/.test(key)
        ? other
        : facts;
    dest.append(el("dt", labels[key] || words(key)), value);
  }
  if (facts.childElementCount) target.append(facts);
  if (other.childElementCount) {
    extra.append(other);
    target.append(extra);
  }
  const evidence = o.fields.source_artifact_id;
  if (typeof evidence === "string" && /^[a-f0-9-]{36}$/i.test(evidence))
    target.append(
      fileView(
        { id: evidence, metadata: { title: "Source evidence" } },
        false,
        o.fields.source_locator,
      ),
    );
  if (o.description) target.append(el("p", o.description, "description"));
  if (o.body) target.append(el("div", o.body, "prose"));
  if (o.artifacts.length) {
    const files = disclosure("Files · " + o.artifacts.length);
    for (const a of o.artifacts) files.append(fileView(a, a.id === current));
    if (o.artifacts.some((a) => a.id === current)) {
      const read = button(
        "Read current capture",
        () => {
          files.open = true;
          const box =
            files.querySelectorAll("details")[
              o.artifacts.findIndex((a) => a.id === current)
            ];
          box.open = true;
          box.scrollIntoView({ block: "center" });
        },
        "read",
      );
      target.append(read);
    }
    target.append(files);
  }
  target.append(connections(o));
  const history = disclosure("History");
  history.ontoggle = async () => {
    if (history.open && history.childElementCount === 1) {
      for (const change of await api("history/" + o.id)) {
        const actor = identity(change.actor_id);
        if (actor) {
          const by = el("div", null, "group");
          by.append(face(actor, "actor"), displayName(actor));
          history.append(by);
        }
        history.append(pretty(change));
      }
    }
  };
  target.append(history);
}
function memberForm() {
  panel("Add member");
  const form = el("form"),
    name = el("input"),
    type = el("select");
  name.placeholder = "Unique handle";
  name.required = true;
  for (const k of ["human", "agent"]) type.append(el("option", k));
  form.append(
    el("label", "Name"),
    name,
    el("label", "Type"),
    type,
    el("button", "Add member", "primary"),
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    const member = await api("users", {
      name: name.value.trim(),
      kind: type.value,
    });
    list();
    openMember(member);
  };
  $("article").append(form);
}
async function openMember(member) {
  panel(displayName(member), {kind: "user", id: member.id});
  const target = $("article");
  const { imported_files = [], source, avatar_image, ...profile } = member.profile;
  target.append(pretty({ ...member, profile }));
  if (me.role === "owner") {
    for (const file of imported_files) target.append(fileView(file));
  }
  if (me.role !== "owner" || me.scope !== "write" || !member.active) return;
  const box = el("div");
  target.append(box);
  const keys = (await api("credentials")).filter(
    (k) => k.user_id === member.id && !k.revoked_at,
  );
  box.append(el("h3", "Access keys"));
  for (const key of keys) {
    const line = el("div", key.scope + " · " + key.id.slice(0, 8));
    if (key.id !== me.credential_id)
      line.append(
        button("Revoke", async () => {
          if (confirm("Revoke this access key?")) {
            await api("revoke", { id: key.id });
            openMember(member);
          }
        }),
      );
    box.append(line);
  }
  const scope = el("select");
  for (const k of profile.read_only ? ["read"] : ["read", "write", "capture"])
    scope.append(el("option", k));
  box.append(
    el("hr"),
    el("small", "Read and write keys can read this whole workspace."),
    scope,
    button(
      "Issue key",
      async () => {
        const key = await api("credentials", {
          user_id: member.id,
          scope: scope.value,
        });
        box.replaceChildren(
          el("h3", "Save this key now. It is shown once."),
          pretty(key.token),
        );
      },
      "primary",
    ),
  );
}
// Descriptions and navigation only. Column definitions come from the live catalog.
const catalogGuide = {
  objects: [
    "One record per trace, source, note or other workspace item. The fields column holds the extra details for each type.",
    "runs",
    "links",
    "artifacts",
  ],
  runs: [
    "One recording per trace, including the ordered events, model and token count. Includes background jobs.",
    "traces",
    "spans",
  ],
  links: [
    "One relationship between two records, spans, files or people.",
    "objects",
    "spans",
    "artifacts",
    "users",
  ],
  artifacts: [
    "One version of a file or capture attached to an object.",
    "objects",
  ],
  users: ["People and agents in the workspace.", "credentials", "changes"],
  changes: [
    "Who changed a record, what changed and when.",
    "object_history",
    "users",
  ],
  credentials: ["Access keys, their permissions and expiry dates.", "users"],
  request_receipts: [
    "Saved request IDs and results that prevent duplicate writes.",
    "users",
  ],
  traces: [
    "One row per conversation with its transcript, model and token count. Excludes background jobs.",
    "spans",
    "conversation_runs",
    "notes",
  ],
  spans: [
    "One row per message, tool call or result in conversation order. Execution telemetry is excluded.",
    "traces",
    "conversation_runs",
  ],
  conversation_runs: [
    "Conversation recordings with their workspace fields, excluding background jobs.",
    "runs",
    "visible",
  ],
  notes: [
    "Notes associated with traces by the older importer. Current notes live in objects.",
    "objects",
  ],
  object_history: [
    "The current record with its first and latest edit details.",
    "objects",
    "changes",
  ],
  visible: [
    "Current objects, excluding deleted and historical records.",
    "objects",
  ],
  visible_links: [
    "Connections whose endpoints are still visible.",
    "links",
    "visible",
  ],
};
function schemaBrowser(out, catalog) {
  const order = [...Object.keys(catalogGuide), ...catalog.map((t) => t.name)];
  const entries = catalog
    .map((t) => ({ ...t, key: t.name, group: t.kind + "s" }))
    .sort((a, b) => order.indexOf(a.key) - order.indexOf(b.key));
  for (const [type, fields] of Object.entries(config.types)) {
    const rules = config.validation?.[type] || {};
    entries.push({
      key: "type/" + type,
      name: cap(type),
      kind: "Object type",
      group: "Object types",
      columns: Object.entries({ ...fields, review_state: "text" }).map(
        ([name, type]) => ({
          name,
          type,
          target: type === "user" ? "users.id" : null,
          rule: rules[name],
        }),
      ),
    });
  }
  const index = el("div", null, "schema-index");
  const select = el("select");
  select.setAttribute("aria-label", "Schema item");
  const detail = el("div", null, "schema-detail");
  const layout = el("div", null, "schema-browser");
  layout.append(index, select, detail);
  out.append(layout);
  const search = $("#find input");
  const href = (key) => "#schema/" + key;
  const link = (key, name = key) => {
    const a = el("a", name);
    a.href = href(key);
    return a;
  };
  function show(item, query) {
    detail.replaceChildren();
    if (!item) {
      detail.append(
        el("p", "No matching tables, views or fields."),
        button("Clear search", () => {
          search.value = "";
          render();
          search.focus();
        }),
      );
      return;
    }
    const custom = item.kind === "Object type";
    const [description, ...related] = custom
      ? [
          "Extra fields for " +
            item.name.toLowerCase() +
            " records, stored in objects.fields. Shared columns such as title and description are in objects.",
          "objects",
        ]
      : catalogGuide[item.key] || [];
    const heading = el("div", null, "group");
    heading.append(el("h2", item.name), el("small", item.kind));
    detail.append(heading);
    if (description) detail.append(el("p", description));
    const table = el("table");
    const head = table.createTHead().insertRow();
    for (const name of [
      custom ? "Field" : "Column",
      "Type",
      item.kind === "Table" ? "Constraint" : custom ? "Rules" : "",
      "References",
    ]) {
      if (name) head.append(el("th", name));
    }
    const body = table.createTBody();
    for (const c of item.columns) {
      const row = body.insertRow();
      if (query && c.name.toLowerCase().includes(query))
        row.className = "match";
      row.insertCell().textContent = c.name;
      row.insertCell().textContent = c.type;
      if (item.kind === "Table")
        row.insertCell().textContent = c.primary
          ? "Primary key"
          : c.nullable
            ? "Optional"
            : "Required";
      if (custom) {
        const rule = c.rule || {};
        row.insertCell().textContent = [
          rule.required ? "Required" : "Optional",
          rule.choices?.join(", "),
          rule.min != null && "Min " + rule.min,
          rule.max != null && "Max " + rule.max,
        ]
          .filter(Boolean)
          .join(" · ");
      }
      const reference = row.insertCell();
      reference.className = "reference";
      if (c.target) reference.append(link(c.target.split(".")[0], c.target));
    }
    if (!item.columns.some((c) => c.target)) {
      for (const row of table.rows) row.lastElementChild.remove();
    }
    for (const cell of table.querySelectorAll("td, th"))
      cell.title = cell.textContent;
    detail.append(table);
    if (related.length) {
      const links = el("div", null, "schema-related");
      links.append(el("small", "Related"));
      for (const key of related) links.append(link(key));
      detail.append(links);
    }
    if (item.key === "objects") {
      const types = el("div", null, "schema-related");
      types.append(el("small", "Fields by type"));
      for (const t of entries.filter((e) => e.kind === "Object type"))
        types.append(link(t.key, t.name));
      detail.append(types);
    }
  }
  function render() {
    const query = search.value.trim().toLowerCase().replaceAll(" ", "_");
    const results = entries.filter(
      (t) =>
        t.name.toLowerCase().includes(query) ||
        t.columns.some((c) => c.name.toLowerCase().includes(query)),
    );
    const selected =
      results.find((t) => href(t.key) === location.hash) || results[0];
    index.replaceChildren();
    select.replaceChildren();
    select.hidden = !selected;
    for (const group of ["Tables", "Views", "Object types"]) {
      const list = results.filter((t) => t.group === group);
      if (!list.length) continue;
      const opts = el("optgroup");
      opts.label = group;
      select.append(opts);
      index.append(el("h3", group));
      for (const t of list) {
        const a = link(t.key, t.name);
        if (t === selected) a.setAttribute("aria-current", "page");
        index.append(a);
        opts.append(new Option(t.name, t.key, false, t === selected));
      }
    }
    if (selected && query && href(selected.key) !== location.hash)
      history.replaceState(null, "", href(selected.key));
    show(selected, query);
    $("section").scrollTop = 0;
    index.querySelector("[aria-current]")?.scrollIntoView({ block: "nearest" });
  }
  select.onchange = () => (location.hash = href(select.value));
  layout.onclick = (e) => {
    const a = e.target.closest("a");
    if (a && !e.metaKey && !e.ctrlKey && !e.shiftKey && !e.altKey) {
      if (detail.contains(a)) search.value = "";
      if (a.hash === location.hash) render();
    }
  };
  search.oninput = render;
  render();
  return render;
}

function showOverlay(out, data) {
  const view = el("div", null, "overlay-view");
  view.append(el("h2", data.workspace || data.name));
  for (const [name, values] of [
    ["Projects", data.projects || []],
    ["Object types", Object.keys(data.types)],
    ["Relationships", data.relations || []],
  ]) {
    const group = el("div", null, "overlay-group");
    group.append(el("h3", name));
    for (const key of values) {
      const part = el(name === "Object types" ? "a" : "span", words(key));
      if (part.tagName === "A") part.href = "#schema/type/" + key;
      group.append(part);
    }
    view.append(group);
  }
  const raw = disclosure("Configuration");
  raw.append(pretty(data));
  view.append(raw);
  out.append(view);
}
let renderSchema;
let refreshing = false;
let activityPage = "";
async function refreshActivity() {
  if (
    refreshing ||
    document.hidden ||
    !["trace", "inbox"].includes(kind) ||
    offset ||
    $("#find input").value ||
    ui.pages?.[kind] ||
    (kind === "trace" && ui.rows?.trace)
  )
    return;
  refreshing = true;
  try {
    await list(true);
  } catch {
    // Keep the last good page during a temporary connection failure.
  } finally {
    refreshing = false;
  }
}

async function list(background = false) {
  const seq = ++listEpoch;
  pageController?.abort();
  pageController = new AbortController();
  const { signal } = pageController;
  renderSchema = null;
  const input = $("#find input");
  pageSearch = null;
  $("#page-tools").replaceChildren();
  input.oninput = null;
  input.placeholder =
    kind === "schema" ? "Find a table, view or field" : "Search";
  const q = kind === "schema" ? "" : input.value.trim();
  const name = q ? "search" : kind;
  document
    .querySelectorAll("nav button[data-kind]")
    .forEach((b) => b.classList.toggle("active", b.dataset.kind === name));
  $("main > section").setAttribute("aria-label", label(name));
  $("#new").hidden =
    name === "trace" ||
    (!(name in config.types) && !(name === "users" && me.role === "owner")) ||
    me.scope !== "write";
  const override = Object.hasOwn(ui.pages || {}, name) && ui.pages[name];
  if (override) {
    $("#pager").replaceChildren();
    const toolbar = el("div");
    let filter;
    const props = {
      kind: name, query: q, toolbar,
      onSearch(fn) { filter = fn; },
    };
    if (await mount(override, $("#list"), signal, props)) {
      if (signal.aborted) return;
      if (toolbar.hasChildNodes()) $("#page-tools").append(toolbar);
      if (filter) {
        pageSearch = () => filter(input.value.trim());
        input.oninput = pageSearch;
        pageSearch();
      }
      return;
    }
    if (signal.aborted) return;
  }
  let params = new URLSearchParams({
    offset,
    q,
  });
  if (!q && name in config.types) params.set("kind", name);
  if (!q && name === "background") {
    params.set("kind", "trace");
    params.set("background", "1");
  }
  if (!q && name === "inbox") params.set("inbox", 1);
  const route = ["links", "users", "overlay", "schema", "search"].includes(name)
    ? name
    : "objects";
  if (route === "links") params.set("labels", "1");
  const data = await api(route + "?" + params);
  if (seq !== listEpoch) return;
  const out = $("#list");
  const focus =
    background && out.contains(document.activeElement)
      ? document.activeElement.closest("[data-id]")?.dataset.id
      : null;
  if (name === "trace" || name === "inbox") {
    const signature = JSON.stringify(data);
    if (background && (signature === activityPage || input.value)) return;
    activityPage = signature;
    const selected = data.find((row) => row.id === current?.id);
    if (
      selected?.kind === "trace" &&
      !$("aside").hidden &&
      !ui.details?.trace &&
      $(".trace-stream")
    ) {
      const title = selected.source_title || selected.title;
      $("aside h2").textContent = $("aside h2").title = title;
    }
  } else activityPage = "";
  out.replaceChildren();
  $("#pager").replaceChildren();
  if (name === "schema") {
    if (!location.hash) history.replaceState(null, "", "#schema/objects");
    renderSchema = schemaBrowser(out, data);
    return;
  }
  if (name === "overlay") {
    if (!location.hash) history.replaceState(null, "", "#overlay");
    showOverlay(out, data);
    return;
  }
  if (!data.length)
    out.append(el("small", offset ? "End of list" : "No results"));
  if (name === "users") indexUsers(data);
  for (const o of data) {
    if (name === "links") {
      const pair = el("div", null, "pair");
      pair.append(
        connectionRow({ ...o, explanation: null }, "from", false),
        connectionRow(o, "to"),
      );
      out.append(pair);
      continue;
    }
    if (name === "users") {
      out.append(
        row(
          o,
          displayName(o),
          [o.kind, o.active ? o.role : "Inactive"],
          () => {
            openMember(o);
          },
        ),
      );
      continue;
    }
    const rowHook = Object.hasOwn(ui.rows || {}, o.kind) && ui.rows[o.kind];
    if (rowHook) {
      const container = el("div", null, "row");
      container.dataset.id = o.id;
      if (await mount(rowHook, container, signal, { record: o })) {
        out.append(container);
        continue;
      }
      if (signal.aborted) return;
    }
    out.append(objectRow(o));
  }
  if (focus)
    out
      .querySelector(`[data-id="${CSS.escape(focus)}"] a`)
      ?.focus({ preventScroll: true });
  if (name !== "users")
    pager($("#pager"), offset, data.length, (x) => {
      offset = x;
      list();
    });
}
function resetPanel() {
  panelController?.abort();
  for (const a of document.querySelectorAll("article a[download]"))
    URL.revokeObjectURL(a.href);
}
function panel(title, record) {
  resetPanel();
  $("aside header .faces")?.remove();
  if (record) $("aside h2").before(avatars(record));
  $("aside h2").title = title;
  $("aside").hidden = false;
  $("aside").scrollTop = 0;
  $("aside h2").textContent = title;
  $("article").replaceChildren();
}
function closePanel() {
  resetPanel();
  current = null;
  document.querySelector(".row.selected")?.classList.remove("selected");
  epoch++;
  $("aside").hidden = true;
  history.replaceState(null, "", location.pathname + location.search);
}
function navigate(id, event) {
  location.hash = id + (event ? "/" + encodeURIComponent(event) : "");
  if (current?.id === id && !event) follow();
}
function follow() {
  if (location.hash.startsWith("#schema/") || location.hash === "#overlay") {
    if (renderSchema && location.hash !== "#overlay") return renderSchema();
    resetPanel();
    $("aside").hidden = true;
    epoch++;
    current = null;
    kind = location.hash === "#overlay" ? "overlay" : "schema";
    offset = 0;
    $("#find input").value = "";
    return list();
  }
  if (kind === "schema") {
    kind = "trace";
    $("#find input").value = "";
    list();
  }
  const [id, event] = location.hash.slice(1).split("/");
  if (id) openItem(id, event && decodeURIComponent(event));
  else closePanel();
}
function edit(o) {
  panel(o.id ? "Edit " + o.kind : "New " + o.kind, o);
  const form = el("form"),
    inputs = {};
  for (const key of [
    "title",
    "description",
    ...(o.kind === "trace" ? [] : ["body"]),
    "fields",
  ]) {
    const label = el("label", cap(key)),
      control = el(key === "title" ? "input" : "textarea");
    inputs[key] = control;
    control.value =
      key === "fields" ? JSON.stringify(o.fields || {}, null, 2) : o[key] || "";
    control.rows = key === "body" ? 9 : 4;
    label.append(control);
    form.append(label);
  }
  form.append(
    el(
      "small",
      "Fields · " + Object.keys(config.types[o.kind] || {}).join(", "),
    ),
    el("hr"),
    el("button", "Save", "primary"),
  );
  form.onsubmit = async (e) => {
    e.preventDefault();
    const body = Object.fromEntries(
      Object.entries(inputs).map(([k, v]) => [k, v.value]),
    );
    body.fields = JSON.parse(body.fields);
    const result = await api(
      "objects" + (o.id ? "/" + o.id : ""),
      o.id
        ? { ...body, revision: o.revision }
        : { ...body, kind: o.kind, evidence: o.evidence },
    );
    list();
    navigate(result.id);
  };
  $("article").append(form);
}
function icon(role, failed) {
  const node = el("i", null, failed ? "failure" : role);
  const path =
    {
      user: "M16 8a4 4 0 1 1-8 0 4 4 0 0 1 8 0M4 21a8 7 0 0 1 16 0",
      assistant: "M12 2v4M4 6h16v14H4zM8 12h2m4 0h2m-6 4h4",
      tool_call: "M14 3a6 6 0 0 0-6 8L2 17l5 5 6-6a6 6 0 0 0 8-7l-4 4-5-5 5-5z",
      tool_result: "M20 5v10H4m6-6-6 6 6 6",
    }[role] || "M5 12h14";
  node.innerHTML =
    '<svg aria-hidden="true" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"><path d="' +
    path +
    '"/></svg>';
  return node;
}
function pairButton(id, isCall, destination) {
  return button(
    isCall ? "Show result" : "Show call",
    () => navigate(id, destination),
    "trace-pair",
  );
}
function spanRow(id, e, speakers) {
  const details = el("details"),
    summary = el("summary");
  summary.title = e.role.replaceAll("_", " ");
  const speaker = e.speaker_id ? identity(e.speaker_id) : speakers[e.role];
  summary.append(
    speaker ? face(speaker, e.role) : icon(e.role, e.error),
    el("span", [e.tool, e.content || e.role].filter(Boolean).join(" · ")),
    el(
      "small",
      e.timestamp
        ? new Date(e.timestamp).toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          })
        : "",
    ),
  );
  details.append(
    summary,
    el("small", summary.title + " · " + e.event_id),
    pretty(e.content || e),
  );
  if (e.pair_event_id)
    details.append(pairButton(id, e.role === "tool_call", e.pair_event_id));
  details.append(
    button("Copy span link", () =>
      navigator.clipboard.writeText(
        location.origin + "/#" + id + "/" + encodeURIComponent(e.event_id),
      ),
    ),
  );
  if (me.scope === "write")
    details.append(
      button("Add linked note", () =>
        edit({
          kind: "note",
          evidence: { kind: "span", id, event_id: e.event_id },
        }),
      ),
    );
  details.dataset.eventId = e.event_id;
  return details;
}

// Keep the current DOM when the user is reading older spans or has a row open.
async function traceReader(id, event, target, seq) {
  const url = "runs/" + id + "?";
  const first = await api(
    url + (event ? "event_id=" + encodeURIComponent(event) : "tail=1"),
  );
  if (seq !== epoch || !target.isConnected) return;
  const info = el("small");
  const meta = el("div", null, "trace-meta");
  meta.append(detailLink(id), info);
  const stream = el("div", null, "trace-stream");
  stream.tabIndex = 0;
  stream.setAttribute("aria-label", "Conversation spans");
  const earlier = button("Earlier ↓", () => load("before"));
  const later = button("↑ Later", () => load("after"));
  const entries = el("div");
  stream.append(later, entries, earlier);
  let start = first.offset,
    end = start + first.events.length;
  let total = first.event_count,
    revision = first.revision;
  let busy = false,
    previous = 0;
  const pinned = () => stream.scrollTop < 24;
  function jumpToLatest() {
    stream.scrollTop = 0;
    previous = stream.scrollTop;
  }
  function update(r) {
    total = r.event_count;
    const title = r.source_title || r.title;
    if (title && current?.id === id)
      $("aside h2").textContent = $("aside h2").title = title;
    info.textContent = r.total_tokens == null
      ? "Tokens unknown"
      : r.total_tokens.toLocaleString() + " tokens";
    earlier.hidden = first.evidence_only || start === 0;
    later.hidden = first.evidence_only || end >= total;
  }
  const human = participants(current).filter(p =>
    p.user.kind === "human" && ["speaker", "contributor"].includes(p.role));
  const speakers = {
    user: human.length === 1 ? human[0].user : undefined,
    assistant: agentIdentity(first.agent),
  };
  const rows = (r) => r.events.map((e) => spanRow(id, e, speakers)).reverse();
  entries.append(...rows(first));
  update(first);
  const controller = new AbortController();
  panelController = controller;
  const { signal } = controller;
  const active = () => !signal.aborted && seq === epoch && stream.isConnected;
  async function load(direction) {
    if (busy || !active() || first.evidence_only) return;
    const before = direction === "before",
      poll = direction === "poll";
    if (before && !start) return;
    if (!before && !poll && end >= total) return;
    busy = true;
    try {
      const from = before ? Math.max(0, start - 50) : end;
      const query = before
        ? "&limit=" + (start - from)
        : poll
          ? "&if_revision=" + revision
          : "";
      const r = await api(url + "offset=" + from + query);
      if (!active() || r.unchanged) return;
      const follow = poll && pinned();
      const anchor = entries.firstElementChild;
      const top = anchor?.getBoundingClientRect().top;
      if (before) {
        entries.append(...rows(r));
        start = r.offset;
      } else {
        // A result may arrive after its matching tool call is already visible.
        for (const item of r.events) {
          if (!item.pair_event_id) continue;
          const pair = entries.querySelector(
            `[data-event-id="${CSS.escape(item.pair_event_id)}"]`,
          );
          if (pair && !pair.querySelector(".trace-pair"))
            pair.append(
              pairButton(id, item.role === "tool_result", item.event_id),
            );
        }
        entries.prepend(...rows(r));
        end += r.events.length;
        if (end >= r.event_count) revision = r.revision;
      }
      update(r);
      if (!before && !follow && anchor) {
        stream.scrollTop += anchor.getBoundingClientRect().top - top;
        previous = stream.scrollTop;
      } else if (follow) {
        jumpToLatest();
        // Drain a burst even when it spans several response pages.
        if (end < total && r.events.length)
          setTimeout(() => {
            if (active() && pinned()) load("poll");
          }, 0);
      }
    } catch (error) {
      if (active() && !poll) notice(error.message);
    } finally {
      busy = false;
    }
  }
  stream.onscroll = () => {
    const y = stream.scrollTop;
    if (y > previous && stream.scrollHeight - y - stream.clientHeight < 180)
      load("before");
    if (y < previous && pinned()) load("after");
    previous = y;
  };
  const poll = () => {
    if (!active() || document.hidden || first.evidence_only) return;
    if (!event || end === total) load("poll");
  };
  const timer = setInterval(poll, 10000);
  signal.addEventListener("abort", () => clearInterval(timer));
  window.addEventListener("focus", poll, { signal });
  target.append(meta, stream);
  const selected =
    event &&
    [...entries.children].find((node) => node.dataset.eventId === event);
  if (selected) {
    selected.open = true;
    stream.scrollTop =
      selected.getBoundingClientRect().top -
      stream.getBoundingClientRect().top +
      stream.scrollTop;
    previous = stream.scrollTop;
  } else jumpToLatest();
}

async function openItem(id, event, start = 0) {
  const seq = ++epoch,
    o = await api("objects/" + id + "?labels=1&limit=200");
  while (o.links.length && o.links.length % 200 === 0 && seq === epoch) {
    const page = await api(
      "objects/" + id + "?labels=1&limit=200&offset=" + o.links.length,
    );
    if (!page.links.length) break;
    o.links.push(...page.links);
  }
  if (seq !== epoch) return;
  if (
    !current &&
    !$("#find input").value &&
    kind === "trace" &&
    o.kind !== "trace"
  ) {
    kind = o.kind;
    offset = 0;
    list();
  }
  current = o;
  panel(o.source_title || o.title, o);
  document
    .querySelectorAll(".row[data-id]")
    .forEach((b) => b.classList.toggle("selected", b.dataset.id === id));
  const detailHook =
    Object.hasOwn(ui.details || {}, o.kind) && ui.details[o.kind];
  if (detailHook) {
    panelController = new AbortController();
    const { signal } = panelController;
    if (
      await mount(detailHook, $("article"), signal, { record: o, event, start })
    )
      return;
    if (signal.aborted || seq !== epoch) return;
  }
  if (o.kind !== "trace") return detailsPage(o, $("article"));
  return traceReader(id, event, $("article"), seq);
}
$("#close").onclick = closePanel;
$("#menu").onclick = () => $("nav").classList.toggle("open");
$("#new").onclick = () => (kind === "users" ? memberForm() : edit({ kind }));
$("#find").onsubmit = (e) => {
  e.preventDefault();
  if (kind === "schema") return renderSchema?.();
  if (pageSearch) return;
  offset = 0;
  list();
};
$("#find input").onsearch = () => {
  if (kind === "schema") return renderSchema?.();
  if (pageSearch) return;
  offset = 0;
  list();
};
// Clear any key left in this tab by the previous release.
try {
  sessionStorage.removeItem("engine");
} catch {}
start().catch((error) => {
  $("#list").textContent = error.message || "Workspace unavailable";
});
