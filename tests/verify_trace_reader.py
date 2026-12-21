"""Browser regression on a new disposable engine_test database only."""

import json
import os
import secrets
import socket
import subprocess
import sys
import time
from urllib.request import Request, urlopen
from playwright.sync_api import sync_playwright


def main():
    db = os.environ["ENGINE_TEST_DATABASE"]
    assert db.startswith("engine_test") and os.environ["PGHOST"] == "127.0.0.1"
    key = secrets.token_hex(32)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = dict(
        os.environ,
        PGDATABASE=db,
        ENGINE_PORT=str(port),
        CFQ_KEYS="team:owner:write:" + key,
        CFQ_EXAMPLES="0",
    )
    cmd = [sys.executable, "-m", "server.engine"]
    subprocess.run(cmd + ["init"], env=env, check=True)
    server = subprocess.Popen(cmd + ["serve"], env=env)
    try:
        for _ in range(60):
            try:
                with urlopen(url + "/health", timeout=1):
                    break
            except OSError:
                time.sleep(0.1)
        with sync_playwright() as pw, pw.chromium.launch(channel="chrome") as browser:
            for width in (1180, 390):
                check_reader(browser, url, key, width)
    finally:
        server.terminate()
        server.wait(timeout=10)


def check_reader(browser, url, key, width):
    def sync(n):
        data = dict(
            agent="codex",
            run_id=str(width),
            total_tokens=11027701 + n,
            spans=[dict(role="user", content=f"Message {i}") for i in range(1, n + 1)],
        )
        req = Request(
            url + "/sync",
            data=json.dumps(data).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
            },
        )
        with urlopen(req) as res:
            return json.load(res)["trace_id"]

    if width == 1180:
        # Supply a local image so the check exercises decoding under the UI CSP.
        req = Request(
            url + "/users",
            data=json.dumps(
                dict(
                    kind="agent",
                    name="codex",
                    profile=dict(
                        avatar_image="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAIAAACQd1PeAAAADElEQVR4nGNQqN0CAAISAVIk1A0oAAAAAElFTkSuQmCC"
                    ),
                )
            ).encode(),
            headers={
                "Authorization": "Bearer " + key,
                "Content-Type": "application/json",
            },
        )
        with urlopen(req) as res:
            assert res.status == 200
    tid = sync(130)
    page = browser.new_page(viewport=dict(width=width, height=760))
    errors = []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.set_default_timeout(5000)
    page.goto(url + "/#" + tid)
    stream = page.locator(".trace-stream")

    def last(n):
        stream.locator(f'[data-event-id="event-{n}"]').wait_for()

    def check_order(newest, oldest):
        ids = stream.locator("details[data-event-id]").evaluate_all(
            "rows => rows.map(row => row.dataset.eventId)"
        )
        assert ids == [f"event-{i}" for i in range(newest, oldest - 1, -1)], ids

    def pinned():
        return stream.evaluate("s => s.scrollTop < 2")

    last(130)
    faces = page.locator("aside header .face")
    assert faces.count() == 2
    assert faces.first.get_attribute("data-kind") == "human"
    faces.last.locator("canvas").wait_for()
    assert faces.last.evaluate("e => getComputedStyle(e).borderRadius") == "50%"
    assert stream.locator("summary .face").count() == 50
    check_order(130, 81)
    assert pinned() and stream.locator("details").count() == 50
    assert sync(131) == tid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    last(131)
    check_order(131, 81)
    assert pinned()
    stream.evaluate("s=>s.scrollTop=s.scrollHeight-65")
    last(31)
    check_order(131, 31)
    assert stream.locator("details").count() == 101
    row = stream.locator('[data-event-id="event-84"]')
    row.locator("summary").click()
    y = row.bounding_box()["y"]
    assert sync(132) == tid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    last(132)
    check_order(132, 31)
    assert not page.locator(".trace-latest, .tabs, #copy").count()
    assert page.locator(".trace-meta a").get_attribute("href") == "#" + tid
    assert page.locator(".trace-meta small").inner_text() == page.evaluate(
        "(11027701 + 132).toLocaleString() + ' tokens'"
    )
    assert page.locator('#types [data-kind="users"]').text_content().endswith("Users")
    assert not page.locator(
        '#types [data-kind="background"], #types [data-kind="overlay"]'
    ).count()
    assert (
        row.get_attribute("open") is not None and abs(row.bounding_box()["y"] - y) < 2
    )
    stream.evaluate("s => s.scrollTop = 0")
    assert pinned()
    assert sync(212) == tid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    last(212)
    check_order(212, 31)
    assert pinned()
    page.goto(url + "/#" + tid + "/event-7")
    stream.locator('[data-event-id="event-7"][open]').wait_for()
    page.locator(".trace-meta a").click()
    last(212)
    check_order(212, 163)
    assert pinned()
    page.locator("#close").click()
    assert not stream.is_visible() and not errors, errors
    for kind in ("task", "source"):
        title = "A long record title that must stay on one line " * 4 + "end"
        record = page.evaluate(
            """async ([kind,title]) => api("objects", {
            kind, title, fields:kind==="task"?{status:"todo"}:{}
        })""",
            [kind, title],
        )
        page.goto(url + "/#" + record["id"])
        heading = page.locator("aside h2")
        heading.wait_for()
        assert heading.get_attribute("title") == title
        assert heading.evaluate("""h => h.scrollWidth > h.clientWidth &&
            getComputedStyle(h).textOverflow === 'ellipsis' &&
            h.clientHeight <= Math.ceil(parseFloat(getComputedStyle(h).lineHeight))""")
        assert page.locator("#close").bounding_box()["x"] > heading.bounding_box()["x"]
        link = page.locator("article a.identifier")
        assert link.get_attribute("href") == "#" + record["id"]
        page.evaluate("navigator.clipboard.writeText = async id => window.copied = id")
        link.click()
        assert page.evaluate("window.copied") == record["id"]
        page.locator("#close").click()
    note = page.evaluate("""async () => api("objects", {kind:"note", title:"Done",
        fields:{review_state:"processed"}})""")
    if width < 780:
        page.locator("#menu").click()
    page.locator('[data-kind="inbox"]').click()
    first = page.locator("#list .row").first
    page.wait_for_function(
        "id => document.querySelector('#list .row')?.dataset.id === id", arg=note["id"]
    )
    assert sync(213) == tid
    page.evaluate("window.dispatchEvent(new Event('focus'))")
    page.wait_for_function(
        "id => document.querySelector('#list .row')?.dataset.id === id", arg=tid
    )
    first.locator("a").click()
    last(213)
    check_order(213, 164)
    assert pinned() and not errors, errors
    print(width, "trace reader and inbox passed")
    page.close()


if __name__ == "__main__":
    main()
