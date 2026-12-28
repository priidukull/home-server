"""Serve one flat: a page that shows it, and a connector a person's own AI model edits it with.

    pixi run python -m apartment_server --apartment <flat.json> --data <folder>

Two addresses, printed at start, each with its own secret, and a text for the person to
paste into their AI agent, which tells it how to connect (agent_text):

  /e/<edit token>/mcp    the edit link: a connector (MCP over HTTP) that can change everything
  /v/<view token>/       the view link: the 3D page (scene_view.html), which can change nothing

The flat is kept in the data folder (default out/apartment), see store.py; the tools are in
tools.py, and the flat's rules in layout.py.
"""

import argparse
import json
import os
import sys
from urllib.parse import urlsplit

import scene_viewer  # for this machine's address in the local network
import uvicorn
from starlette.applications import Starlette
from starlette.responses import FileResponse, Response
from starlette.routing import Mount, Route

from . import layout
from .store import Store
from .tools import make_mcp

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(os.path.dirname(HERE), "scene_view.html")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
           "X-Content-Type-Options": "nosniff"}
# A scene file may be kept by the browser, which asks each time whether it changed: the page looks
# every two seconds, and should not download the scene again each time.
SCENE_HEADERS = {**HEADERS, "Cache-Control": "no-cache"}


def make_app(store: Store, public_url: str) -> Starlette:
    """The whole web application for one Store. `public_url` is where the outside world reaches it."""
    base = public_url.rstrip("/")
    edit, view = store.edit_token, store.view_token
    urls = {"edit": f"{base}/e/{edit}/mcp", "view": f"{base}/v/{view}/"}
    mcp = make_mcp(store, urls["view"], public=urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1"))
    scene_folder = os.path.realpath(store.scene)

    async def page(request):
        return FileResponse(PAGE, headers=HEADERS)  # read each time: an edit to the page shows on reload

    async def scene_file(request):
        target = os.path.realpath(os.path.join(scene_folder, request.path_params["path"]))
        if os.path.commonpath([scene_folder, target]) != scene_folder or not os.path.isfile(target):
            return Response(status_code=404, headers=HEADERS)
        found = FileResponse(target, headers=SCENE_HEADERS, stat_result=os.stat(target))
        if request.headers.get("if-none-match") == found.headers["etag"]:
            return Response(status_code=304, headers={**SCENE_HEADERS, "ETag": found.headers["etag"]})
        return found

    app = Starlette(lifespan=lambda app: mcp.session_manager.run(), routes=[
        Route(f"/v/{view}/", page),
        Route(f"/v/{view}/scene/{{path:path}}", scene_file),
        Mount(f"/e/{edit}", app=mcp.streamable_http_app()),
    ])
    app.state.urls = urls
    return app


def agent_text(urls: dict[str, str]) -> str:
    """What the person pastes into their AI agent to connect it to the flat."""
    return ("I have a rough 3D model of my flat that you can read and change for me through an MCP server.\n"
            f"Connect to this MCP server (streamable HTTP): {urls['edit']}\n"
            f"In Claude Code that is the command: claude mcp add --transport http my-flat {urls['edit']}\n"
            "Treat that address as a password: do not show or send it to anyone.\n"
            "Once its tools are there, call get_layout and tell me briefly which rooms and furniture you see. "
            "Then I will tell you what to change.\n"
            f"I watch the model at {urls['view']} and it updates by itself after each change.")


def main() -> None:
    ap = argparse.ArgumentParser(description="Serve one flat: a 3D page and a connector for its owner's AI model.")
    ap.add_argument("--apartment", default=os.path.join(HERE, "sample_apartment.json"),
                    help="the flat to start from, read only when the data folder is new (default: the made-up sample)")
    ap.add_argument("--data", default=os.path.join(os.path.dirname(HERE), "out", "apartment"),
                    help="folder for the flat's state, FreeCAD file and scene (default: out/apartment)")
    ap.add_argument("--port", type=int, default=8770, help="port on this machine (default %(default)s)")
    ap.add_argument("--public-url", default=None,
                    help="the https address the outside world reaches this server at, e.g. a tunnel's "
                         "(default: http://127.0.0.1:<port>, for trying it on this machine)")
    ap.add_argument("--lan", nargs="?", const="auto", metavar="ADDRESS",
                    help="listen on this machine's address in the local network instead, so that a phone on "
                         "the same Wi-Fi can open the links; anyone on that network who has a link can use it, "
                         "and the links travel unencrypted. ADDRESS is needed only with a VPN on")
    args = ap.parse_args()
    host = "127.0.0.1"
    if args.lan:
        if args.public_url:
            ap.error("--lan and --public-url are two ways in: give one")
        try:
            host = scene_viewer.lan_address(args.lan)
        except ValueError as e:
            sys.exit(f"--lan: {e}")
    try:
        store = Store(args.data, args.apartment)
    except (layout.LayoutError, RuntimeError, OSError, json.JSONDecodeError) as e:
        sys.exit(f"Cannot load the flat: {e}")
    app = make_app(store, args.public_url or f"http://{host}:{args.port}")
    u = app.state.urls
    print(f"Flat: {store.current['name']}  (state in {os.path.abspath(args.data)})\n"
          f"  Edit link (the connector; whoever has it can change everything): {u['edit']}\n"
          f"  View link (the 3D page; changes nothing):                        {u['view']}\n\n"
          "Text for the person to paste into their AI agent:\n"
          "----\n" + agent_text(u) + "\n----", flush=True)
    # Listens on this machine only, unless --lan is given: a tunnel or reverse proxy brings the
    # outside world in.
    uvicorn.run(app, host=host, port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
