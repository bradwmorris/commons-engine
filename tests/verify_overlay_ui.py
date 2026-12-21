"""Browser smoke test on a fresh disposable overlay. Needs Docker Compose and Playwright."""

import argparse
import json
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]


def command(name, *args):
    subprocess.run(
        [sys.executable, ROOT / "scripts" / name, *args], cwd=ROOT, check=True
    )


def verify(page, url, entry, workspace_id):
    page.set_default_timeout(6000)
    page.goto(url)
    page.get_by_text("Field Lab", exact=True).first.wait_for()
    assert page.locator("#types > :first-child").get_attribute("data-kind") == "inbox"
    page.locator('nav [data-kind="inbox"]').click()
    page.get_by_role("region", name="Inbox", exact=True).wait_for()
    assert not page.locator("section > header h1").count()
    assert (
        page.evaluate("async () => (await api('overlay')).workspace_id") == workspace_id
    )
    page.evaluate(
        """async () => api("objects", {kind:"task", title:"Check soil",fields:{status:"todo"}})"""
    )
    page.locator('[data-kind="task"]').click()
    page.locator("#list button.row").first.click()
    page.locator("aside h2").filter(has_text="Check soil").wait_for()

    def show(js):
        entry.write_text(js)
        page.goto(url + "?test")
        page.reload()

    show("""export default {
      navigation({root,go}) {
        const b=document.createElement('button')
        b.textContent='Field notes'
        b.onclick=()=>go('task')
        root.append(b)
      },
      rows:{ task({root,record,open}) {
        const b=document.createElement('button')
        b.textContent='Review '+record.title
        b.onclick=()=>open(record.id)
        root.append(b)
      }},
      details:{ task({root,record}) {root.textContent='Status '+record.fields.status} }
    }""")
    page.get_by_text("Field notes").click()
    page.get_by_text("Review Check soil").click()
    page.locator("article").get_by_text("Status todo").wait_for()
    show("""export default {app: async ({root,api})=>{
      root.textContent='Workspace '+(await api('overlay')).name
    }}""")
    page.get_by_text("Workspace Field Lab").wait_for()
    assert not page.locator("nav").count()
    page.goto(url + "?base=1")
    page.locator('nav [data-kind="task"]').click()
    page.locator("#list .record").first.wait_for()
    for broken in (
        'export default {app(){throw Error("test")}}',
        'export default {pages:{task(){throw Error("test")}}}',
        "export default {",
    ):
        show(broken)
        page.locator('nav [data-kind="task"]').click()
        page.locator("#list .record").first.wait_for()
        page.get_by_role("alert").filter(has_text="Using the default").wait_for()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--subnet")
    parser.add_argument("--channel")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as d:
        root = Path(d).resolve() / "example"
        command("overlay.py", "init", root)
        path = root / "config/workspace.json"
        config = json.loads(path.read_text())
        config.update(name="Field Lab", ui={"entry": "index.js"})
        path.write_text(json.dumps(config))
        entry = root / "config/ui/index.js"
        entry.parent.mkdir()
        shutil.copyfile(root / "examples/task-page/index.js", entry)
        flags = ["--port", str(args.port)]
        if args.subnet:
            flags += ["--subnet", args.subnet]
        try:
            command("preview.py", root, *flags)
            with sync_playwright() as pw:
                browser = pw.chromium.launch(channel=args.channel)
                verify(
                    browser.new_page(),
                    f"http://127.0.0.1:{args.port}/",
                    entry,
                    config["workspace_id"],
                )
                browser.close()
        finally:
            command("preview.py", root, "--stop")
    print(
        "Verified custom page, row, details, navigation, full UI, safe mode and fallback."
    )


if __name__ == "__main__":
    main()
