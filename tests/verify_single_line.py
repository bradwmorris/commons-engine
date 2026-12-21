"""Measure actual row geometry across all installed sections without editing data."""

import argparse

from playwright.sync_api import sync_playwright

CHECK = """() => {
 const faults = new Set();
 const visible = e => e.getClientRects().length > 0;
 const rows = [...document.querySelectorAll(
 '.row,.ut-row,.ut-card,.ut-head,summary,aside header,section header,.schema-detail tr,.connections .group,.trace-meta'
 )].filter(visible);
 for (const row of rows) {
   const name = row.className || row.tagName;
   const box = row.getBoundingClientRect();
   if (row.matches('.ut-row,.ut-card,.row,summary') && box.height>58)
     faults.add(name+' height '+box.height);
   if (row.scrollWidth>row.clientWidth+1 && !row.matches('tr'))
     faults.add(name+' overflow '+(row.scrollWidth-row.clientWidth));
   for(const child of [...row.children].filter(visible)){
     const rect=child.getBoundingClientRect();
     if(Math.abs((rect.top+rect.bottom-box.top-box.bottom)/2)>4)
       faults.add(name+' misaligned '+child.tagName);
   }
 }
 for(const e of document.querySelectorAll(
 '.ut-title,.ut-info > *,.record,aside header h2,.row > span:not(.faces,.face),summary > span:not(.faces,.face),.schema-index a,.schema-detail td,.schema-detail h2,.graph strong,.connections h3'
 )){
   if(!visible(e)) continue;
   const s=getComputedStyle(e);
   if(!e.clientWidth || (e.matches(".ut-title, .row .record") && e.clientWidth<32) || s.whiteSpace!=='nowrap' ||
      (e.scrollWidth>e.clientWidth+1 && s.textOverflow!=='ellipsis'))
     faults.add('label '+(e.className||e.tagName)+' '+e.clientWidth+' '+s.whiteSpace+' '+s.textOverflow);
 }
 return [rows.length,[...faults]];
}"""


def check(browser, url):
    p = browser.new_page(viewport={"width": 1280, "height": 800})
    p.set_default_timeout(16000)
    errors = []
    p.on("pageerror", lambda e: errors.append(type(e).__name__))
    p.goto(url)
    p.locator("#types button").first.wait_for()
    p.locator("#list > *").first.wait_for(state="attached")
    sections = p.locator("#types button").evaluate_all(
        "buttons=>buttons.map(b=>b.dataset.kind)"
    )
    total = 0

    def widths(label):
        nonlocal total
        for width in (
            1920,
            1440,
            1280,
            1100,
            990,
            900,
            810,
            781,
            780,
            760,
            600,
            480,
            390,
            320,
        ):
            p.set_viewport_size({"width": width, "height": 820})
            count, faults = p.evaluate(CHECK)
            total += count
            if faults:
                errors.append((label, width, faults))
        p.set_viewport_size({"width": 1280, "height": 820})

    for section in sections:
        old = p.locator("#list > *").first.element_handle()
        p.locator(f'#types [data-kind="{section}"]').click()
        old.wait_for_element_state("hidden")
        p.locator("#list > *").first.wait_for(state="attached")
        view = p.locator('select[aria-label="Task view"]')
        if section == "task" and view.count():
            p.locator(".ut-done").click()
            for box in p.locator("details.ut-backlog:not([open]) > summary").all():
                box.click()
        modes = ["dates", "list", "board"] if view.count() else [None]
        for mode in modes:
            if mode:
                view.select_option(mode)
            label = mode or section
            widths(label)
            link = p.locator(
                "#list .ut-title:visible,#list a.record:visible,#list button.row:visible"
            ).first
            if link.count() and section != "links":
                link.click()
                p.locator("aside article > *").first.wait_for(state="attached")
                widths(label + " split")
                p.locator("#close").click()
        if section == "inbox":
            search = p.locator("#find input")
            search.fill("a")
            before = p.locator("#list > *").first.element_handle()
            search.press("Enter")
            before.wait_for_element_state("hidden")
            widths("search")
        print(section, total, "row checks,", len(errors), "failures", flush=True)
    p.close()
    assert not errors


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "urls", nargs="+", help="Trusted Engine URLs with representative records"
    )
    args = parser.parse_args()
    with sync_playwright() as pw, pw.chromium.launch(channel="chrome") as browser:
        for url in args.urls:
            check(browser, url)
