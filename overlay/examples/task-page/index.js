// Copy to config/ui/index.js and add "ui": {"entry": "index.js"} in workspace.json.
// Engine provides the sidebar, search, detail panel and all other pages.
async function task({ root, api, open, signal }) {
  const size = 25;
  const rows = document.createElement("div");
  const more = document.createElement("button");
  more.textContent = "Load more tasks";
  let offset = 0;

  async function load() {
    more.disabled = true;
    try {
      const tasks = await api(`objects?kind=task&offset=${offset}&limit=${size}`);
      if (signal.aborted) return;
      if (!tasks.length && !offset) rows.textContent = "No tasks yet.";
      for (const item of tasks) {
        const row = document.createElement("button");
        row.className = "row";
        row.dataset.id = item.id;
        row.onclick = () => open(item.id);
        const title = document.createElement("span");
        title.textContent = item.title;
        const status = document.createElement("small");
        status.textContent = item.fields.status || "No status";
        row.append(title, status);
        rows.append(row);
      }
      offset += tasks.length;
      more.hidden = tasks.length < size;
    } finally {
      more.disabled = false;
    }
  }

  more.onclick = load;
  root.append(rows, more);
  await load();
}

export default { pages: { task } };
