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
let preferredMode;
try {
  preferredMode = localStorage.getItem("commons.appearance");
} catch {}
function applyMode() {
  const dark = preferredMode ? preferredMode === "dark" : systemDark.matches;
  document.documentElement.dataset.mode = dark ? "dark" : "light";
  $("#appearance span").textContent = dark ? "Light mode" : "Dark mode";
}
$("#appearance").onclick = () => {
  preferredMode = document.documentElement.dataset.mode === "dark" ? "light" : "dark";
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
    users: "People & agents",
    overlay: "Inventory",
    schema: "Schema",
    links: "Connections",
    background: "Background jobs",
    inbox: "Inbox",
    search: "Search",
  })[k] || cap(k) + "s";
async function start() {
  me = await api("me");
  config = await api("overlay");
  $("#brand").textContent = config.name;
  document.body.style.setProperty("--brand-color", config.theme);
  $("#types").replaceChildren();
  for (const k of [
    ...Object.keys(config.types),
    "background",
    "inbox",
    "links",
    "users",
    "overlay",
    "schema",
  ]) {
    if (k === "inbox" || k === "users") $("#types").append(el("hr"));
    const b = button(label(k), () => {
      kind = k;
      offset = 0;
      $("#find input").value = "";
      $("nav").classList.remove("open");
      closePanel();
      list();
    });
    b.prepend(el("i", icons[k] || "•"));
    b.dataset.kind = k;
    $("#types").append(b);
  }
  await list();
  follow();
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
function row(icon, text, meta, fn) {
  const b = button("", fn, "row");
  b.append(el("i", icon), el("span", text));
  for (const m of meta) if (m) b.append(el("small", m));
  return b;
}
function refLink(r, title) {
  return row(
    icons[r.kind] || "↗",
    title || r.kind + " · " + r.id,
    [],
    async () => {
      if (r.kind === "artifact") {
        const a = await api("artifacts/" + r.id);
        panel("Evidence");
        $("article").append(pretty(r.locator || a.metadata));
        if (a.content_base64) {
          const data = Uint8Array.from(atob(a.content_base64), (x) =>
            x.charCodeAt(0),
          );
          const link = el("a", "Download version");
          link.download = a.metadata.name || a.id;
          link.href = URL.createObjectURL(new Blob([data]));
          $("article").append(link);
          if (!new TextDecoder().decode(data.slice(0, 2000)).includes("\0"))
            $("article").append(pretty(new TextDecoder().decode(data)));
        }
        return;
      }
      if (r.kind === "user") {
        panel("Member");
        $("article").append(
          pretty((await api("users")).find((x) => x.id === r.id)),
        );
        return;
      }
      navigate(r.id, r.event_id);
    },
  );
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
  panel(member.name);
  const target = $("article");
  target.append(pretty(member));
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
  for (const k of ["read", "write", "capture"]) scope.append(el("option", k));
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
async function list() {
  const seq = ++listEpoch;
  const q = $("#find input").value.trim();
  const name = q ? "search" : kind;
  document
    .querySelectorAll("#types button")
    .forEach((b) => b.classList.toggle("active", b.dataset.kind === name));
  $("h1").textContent = label(name);
  $("#new").hidden =
    name === "trace" ||
    (!(name in config.types) && !(name === "users" && me.role === "owner")) ||
    me.scope !== "write";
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
  const data = await api(route + "?" + params);
  if (seq !== listEpoch) return;
  const out = $("#list");
  out.replaceChildren();
  $("#pager").replaceChildren();
  if (name === "overlay" || name === "schema") {
    out.append(pretty(data));
    return;
  }
  if (!data.length)
    out.append(el("small", offset ? "End of list" : "No results"));
  for (const o of data) {
    if (name === "links") {
      out.append(
        refLink(
          o.from_ref,
          o.relation + " · " + (o.explanation || o.from_ref.kind),
        ),
        refLink(o.to_ref),
      );
      continue;
    }
    if (name === "users") {
      out.append(
        row(
          "◎",
          o.profile.display_name || o.name,
          [o.kind, o.active ? o.role : "Inactive"],
          () => {
            openMember(o);
          },
        ),
      );
      continue;
    }
    const b = row(
      icons[o.kind] || "•",
      o.title,
      [
        o.agent || o.fields?.status || o.kind,
        o.synced_at && new Date(o.synced_at).toLocaleDateString(),
      ],
      () => navigate(o.id),
    );
    b.dataset.id = o.id;
    out.append(b);
  }
  if (name !== "users")
    pager($("#pager"), offset, data.length, (x) => {
      offset = x;
      list();
    });
}
function panel(title) {
  $("aside").hidden = false;
  $("aside").scrollTop = 0;
  $("aside h2").textContent = title;
  $("article").replaceChildren();
}
function closePanel() {
  epoch++;
  $("aside").hidden = true;
  history.replaceState(null, "", location.pathname);
}
function navigate(id, event) {
  location.hash = id + (event ? "/" + encodeURIComponent(event) : "");
  if (current?.id === id && !event) follow();
}
function follow() {
  const [id, event] = location.hash.slice(1).split("/");
  if (id) openItem(id, event && decodeURIComponent(event));
  else closePanel();
}
function edit(o) {
  panel(o.id ? "Edit " + o.kind : "New " + o.kind);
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
async function openItem(id, event, start = 0) {
  const seq = ++epoch,
    o = await api("objects/" + id);
  if (seq !== epoch) return;
  current = o;
  panel(o.title);
  document
    .querySelectorAll(".row[data-id]")
    .forEach((b) => b.classList.toggle("selected", b.dataset.id === id));
  const target = $("article"),
    tabs = el("div", null, "tabs"),
    body = el("div");
  target.append(tabs, body);
  const tab = (name, fn) =>
    tabs.append(
      button(name, async () => {
        body.replaceChildren();
        await fn();
      }),
    );
  if (o.kind === "trace") {
    const r = await api(
      "runs/" +
        id +
        "?offset=" +
        start +
        (event ? "&event_id=" + encodeURIComponent(event) : ""),
    );
    if (seq !== epoch) return;
    target.prepend(
      el(
        "small",
        [
          r.agent,
          r.model,
          r.total_tokens == null
            ? "Tokens unknown"
            : r.total_tokens.toLocaleString() + " tokens",
          r.event_count + " spans",
        ]
          .filter(Boolean)
          .join(" · "),
      ),
    );
    const show = () => {
      let selected;
      for (const e of r.events) {
        const details = el("details"),
          summary = el("summary");
        summary.title = e.role.replaceAll("_", " ");
        summary.append(
          icon(e.role, e.error),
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
          details.append(
            button(e.role === "tool_call" ? "Show result" : "Show call", () =>
              navigate(id, e.pair_event_id),
            ),
          );
        details.append(
          button("Copy span link", () =>
            navigator.clipboard.writeText(
              location.origin +
                "/#" +
                id +
                "/" +
                encodeURIComponent(e.event_id),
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
        if (e.event_id === event) {
          details.open = true;
          selected = details;
        }
        body.append(details);
      }
      const f = el("footer");
      body.append(f);
      pager(
        f,
        r.offset,
        r.events.length,
        (x) => {
          history.replaceState(null, "", "#" + id);
          openItem(id, null, x);
        },
        !r.evidence_only && r.offset + r.events.length < r.event_count,
      );
      selected?.scrollIntoView({ block: "center" });
    };
    tab("Spans", show);
    show();
  } else {
    const show = () =>
      body.append(
        el("p", o.description),
        pretty(o.body || ""),
        pretty(o.fields),
      );
    tab("Details", show);
    show();
  }
  tab("Links · " + o.links.length, () => {
    for (const l of o.links) {
      const out = l.from_ref.id === id,
        r = out ? l.to_ref : l.from_ref;
      body.append(
        refLink(
          r,
          (out ? "→ " : "← ") + l.relation + " · " + (l.explanation || r.kind),
        ),
      );
    }
  });
  if (o.artifacts.length)
    tab("Files", () =>
      o.artifacts.forEach((a) =>
        body.append(
          refLink({ kind: "artifact", id: a.id }, a.kind + " · " + a.state),
        ),
      ),
    );
  tab("History", async () => body.append(pretty(await api("history/" + id))));
  if (me.scope === "write") tab("Edit", () => edit(o));
}
$("#close").onclick = closePanel;
$("#copy").onclick = () => navigator.clipboard.writeText(location.href);
$("#menu").onclick = () => $("nav").classList.toggle("open");
$("#new").onclick = () =>
  kind === "users"
    ? memberForm()
    : edit({ kind });
$("#find").onsubmit = (e) => {
  e.preventDefault();
  offset = 0;
  list();
};
$("#find input").onsearch = () => {
  offset = 0;
  list();
};
window.onhashchange = follow;
window.onkeydown = (e) => {
  if (e.key === "Escape") closePanel();
};
// Clear any key left in this tab by the previous release.
try { sessionStorage.removeItem("engine"); } catch {}
start().catch((error) => {
  $("#list").textContent = error.message || "Workspace unavailable";
});
