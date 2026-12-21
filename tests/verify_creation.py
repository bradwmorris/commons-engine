"""Read-only verification with existing objects, no fixtures or database setup."""

from argparse import ArgumentParser
from uuid import UUID

from covey import request
from server.origins import result_pairs, save_results


def pages(get, path, field):
    offset = 0
    while True:
        page = get(f"{path}?limit=100&offset={offset}")[field]
        yield from page
        if len(page) < 100:
            break
        offset += len(page)


def verify(get, target, thread):
    (link,) = (
        row
        for row in pages(get, "/objects/" + target, "links")
        if row["relation"] == "created"
        and row["to_ref"] == {"kind": "object", "id": target}
    )
    source = link["from_ref"]
    assert source["kind"] == "span"
    trace = source["id"]
    assert link in pages(get, "/objects/" + trace, "links")
    run = get("/runs/" + trace + "?limit=1")
    assert run["agent"] == "codex" and run["run_id"] == thread
    events = list(pages(get, "/runs/" + trace, "events"))
    call, result = next(
        pair
        for pair in result_pairs(events, 0)
        if pair[1]["event_id"] == source["event_id"]
    )
    assert target in result["content"]
    assert list(result_pairs([call, result], 1)) == [(call, result)]
    assert not list(result_pairs([call, result], 2))
    return call, result


if __name__ == "__main__":
    parser = ArgumentParser()
    parser.add_argument("workspace")
    parser.add_argument("thread", type=UUID)
    parser.add_argument("target", type=UUID)
    args = parser.parse_args()
    assert request(path="/overlay").get("workspace_id") == args.workspace
    pair = verify(lambda path: request(path=path), str(args.target), str(args.thread))
    assert any(saved["id"] == str(args.target) for saved in save_results(*pair))
    print("Verified one bidirectional link to the first save result.")
