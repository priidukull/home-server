"""Serve one flat: a page that shows it, and a connector a person's own AI model edits it with.

    pixi run python -m apartment_server --apartment <flat.json> --data <folder>

Two addresses, printed at start, each with its own secret, and a text for the person to
paste into their AI agent, which tells it how to connect (agent_text):

  /e/<edit token>/mcp    the edit link: a connector (MCP over HTTP) that can change everything
  /v/<view token>/       the view link: the 3D page (scene_view.html), which can change nothing

The flat is kept in the data folder (default out/apartment): state.json (the flat as it is
now, as it was authored, and the two secrets), model.FCStd and scene/, the scene folder the
page shows. Every change rebuilds the last two.
"""

import argparse
import json
import os
import secrets
import sys
from urllib.parse import urlsplit

import uvicorn
from mcp.server.fastmcp import FastMCP, Image
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.responses import FileResponse, Response
from starlette.routing import Mount, Route

from . import fcbuild, layout, plan

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(os.path.dirname(HERE), "scene_view.html")
HEADERS = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer", "X-Robots-Tag": "noindex, nofollow",
           "X-Content-Type-Options": "nosniff"}
# A scene file may be kept by the browser, which asks each time whether it changed: the page looks
# every two seconds, and should not download the scene again each time.
SCENE_HEADERS = {**HEADERS, "Cache-Control": "no-cache"}
STRUCTURE = ("This changes the flat's structure: do it only when the person says the plan is wrong or asks for "
             "this change, never to make furniture fit.")


def _write_json(path, data):
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


class Store:
    """The flat as it is now and as it was authored, its FreeCAD file and its scene folder; all on disk."""

    def __init__(self, folder, source):
        os.makedirs(folder, exist_ok=True)
        self.fcstd = os.path.join(folder, "model.FCStd")
        self.scene = os.path.join(folder, "scene")
        self._state_path = os.path.join(folder, "state.json")
        if os.path.exists(self._state_path):
            with open(self._state_path, encoding="utf-8") as f:
                self.state = json.load(f)
            self.state["current"] = layout.check(self.state["current"])
        else:
            with open(source, encoding="utf-8") as f:
                authored = json.load(f)
            self.state = {"authored": authored, "current": layout.check(authored),
                          "edit_token": secrets.token_urlsafe(24), "view_token": secrets.token_urlsafe(24)}
            _write_json(self._state_path, self.state)
        fcbuild.build(self.current, self.fcstd, self.scene)

    @property
    def current(self):
        return self.state["current"]

    def apply(self, apartment):
        """Make `apartment` the current flat. If its model can't be built, nothing changes."""
        try:
            fcbuild.build(apartment, self.fcstd, self.scene)
        except RuntimeError as e:
            raise layout.LayoutError(f"the model could not be built with this change ({e}); nothing was changed")
        self.state["current"] = apartment
        _write_json(self._state_path, self.state)

    def reset(self):
        """Back to the flat as it was authored, whatever was changed since."""
        self.apply(layout.check(self.state["authored"]))


def make_mcp(store, urls, public):
    """The connector: the tools a person's AI model gets."""
    mcp = FastMCP(
        "Flat model",
        instructions=(
            "A rough 3D model of the person's flat, which these tools read and edit. Call get_layout before the "
            "first edit to learn the rooms, the coordinates and every id; call get_plan to see the floor plan as "
            "an image. The flat is a tree of nodes: a wall holds its openings, and an object can hold other "
            "objects, which move and go with it. All lengths are millimetres: convert feet and inches yourself. "
            "Furniture can be added, moved, changed and removed freely. Walls, openings (doors, windows, gaps), "
            "rooms, the ceiling height and objects marked built_in (radiators, fireplaces) are the flat itself: "
            "change them only when the "
            "person says the plan is wrong or asks for that change, never to make furniture fit. Each edit "
            "returns warnings (overlaps, objects through walls, blocked doors, objects outside every room): tell "
            "the person about them or fix them. An edit that could not be built is refused with the reason. "
            "Edits show within seconds on the 3D page whose address get_layout gives; there is no undo, and "
            "reset_to_original discards every change."),
        stateless_http=True, json_response=True,
        # The Host check guards a server on localhost against rebound DNS names. A public
        # address is guarded by the secret in its path instead.
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=not public,
                                                     allowed_hosts=["127.0.0.1:*", "localhost:*", "[::1]:*"]),
    )
    def done(what, type=None, node_id=None, **more):
        """What an edit answers: for an object its own warnings, for structure the whole flat's."""
        result = {"done": what, "view": urls["view"], **more,
                  "warnings": layout.warnings(store.current, only=node_id if type == "object" else None)}
        if type:
            result[type] = node = layout.find(store.current, type, node_id)
            if node.get("built_in"):
                result["note"] = "This object is a built-in feature of the flat, not furniture."
        return result

    def applied(new, what, type, node_id):
        """Make `new` the flat, and answer for the node that was added or changed."""
        store.apply(new)
        return done(what, type, node_id)

    def removed(type, node_id):
        """Take a node out with everything under it, and answer with what went."""
        new, gone = layout.remove(store.current, type, node_id)
        store.apply(new)
        under = f" and the {len(gone) - 1} under it" if len(gone) > 1 else ""
        return done(f"removed {type} {node_id}{under}", removed=gone)

    def pair(old, a, b):
        """A point with the coordinates given, and the old one's for those left out; None if none is given."""
        return None if a is None and b is None else [old[0] if a is None else a, old[1] if b is None else b]

    @mcp.tool()
    def get_layout() -> dict:
        """The whole flat: how its tree, coordinates and units work, and its nodes (rooms, walls, openings
        and objects), each with its id, type, place and size; what is structure or built in, the kinds of
        object that can be added, the current warnings, a note on the model's accuracy, and the address of
        the 3D page."""
        return {**layout.describe(store.current), "view": urls["view"]}

    @mcp.tool()
    def get_plan() -> Image:
        """The floor plan as an image: north up, a grid line every metre numbered in mm, each object
        outlined with its id (the thick side is its front), doors and windows named."""
        return Image(data=plan.plan_png(store.current), format="png")

    # ---- objects
    @mcp.tool()
    def add_object(kind: str, x: float, y: float, width: float, depth: float, height: float, colour: str,
                   label: str | None = None, rotation: float = 0, elevation: float = 0, built_in: bool | None = None,
                   parts: list[dict] | None = None, parent_id: str | None = None) -> dict:
        """Add a piece of furniture or another object. `kind` is one of get_layout's kinds; x, y (mm) is the
        middle of its footprint. For a thing that is none of the kinds (a piano, a bicycle), use kind "box",
        give its real size and a label, and its shape as `parts`: a list of boxes, cylinders and balls placed
        by shares of that size, as get_layout's `shapes` explains. Width, depth and height (mm) and `colour`
        (like #8a8f98) are the real thing's: no kind has a usual size or colour, so ask the person, or
        estimate and tell them what you assumed. `rotation` in degrees counterclockwise (at 0 the front faces
        south); `elevation` mm above the floor; `label` any text. `parent_id` attaches it to an object it
        belongs to and moves with (a lamp on a table): x, y are then from the middle of that object's
        footprint and `elevation` above its underside (a table's height puts a thing on it), as get_layout's
        conventions explain. `built_in` marks a feature of the flat (the default for a radiator or a
        fireplace): add one only when the person says the flat has it. Returns the new object with its id."""
        new, oid = layout.add_object(store.current, kind, [x, y], [width, depth, height], colour, label, built_in=built_in,
                                     rotation=rotation, elevation=elevation, parts=parts, parent=parent_id)
        return applied(new, f"added {oid}", "object", oid)

    @mcp.tool()
    def move_object(object_id: str, x: float | None = None, y: float | None = None, rotation: float | None = None,
                    elevation: float | None = None, parent_id: str | None = None) -> dict:
        """Move or turn an object, with the objects attached to it. Give only what changes: x, y (mm, the
        middle of its footprint), rotation (degrees counterclockwise; at 0 the front faces south) or
        elevation (mm above the floor); for an attached object these are in its parent's frame, as
        get_layout's conventions explain. `parent_id` attaches it to another object, or with an empty text
        to none: it stays where it stands, and from then on moves with that object; x, y, rotation and
        elevation given with it are in the new parent's frame. Move an object marked built_in only when the
        person says the plan has it in the wrong place."""
        flat = store.current if parent_id is None else layout.attach(store.current, object_id, parent_id or None)
        obj = layout.find(flat, "object", object_id)
        return applied(layout.change(flat, "object", object_id, position=pair(obj["position"], x, y), rotation=rotation,
                                     elevation=elevation), f"moved {object_id}", "object", object_id)

    @mcp.tool()
    def change_object(object_id: str, width: float | None = None, depth: float | None = None,
                      height: float | None = None, colour: str | None = None, label: str | None = None,
                      kind: str | None = None, built_in: bool | None = None,
                      parts: list[dict] | None = None) -> dict:
        """Resize, recolour, rename, retype or reshape an object. Give only what changes: width, depth, height
        (mm), colour (like #8a8f98), label (any text), kind (one of get_layout's kinds), built_in (whether it is
        a feature of the flat) or parts (its whole shape, as get_layout's `shapes` explains; an empty list
        gives it its kind's usual shape again). Objects attached to it stay where they are on it. Change an
        object marked built_in only when the person says the plan has it wrong."""
        obj = layout.find(store.current, "object", object_id)
        size = None
        if not (width is None and depth is None and height is None):
            size = [s if new is None else new for s, new in zip(obj["size"], (width, depth, height))]
        return applied(layout.change(store.current, "object", object_id, size=size, colour=colour, label=label, kind=kind,
                                     built_in=built_in, parts=parts), f"changed {object_id}", "object", object_id)

    @mcp.tool()
    def remove_object(object_id: str) -> dict:
        """Take an object out of the flat, with the objects attached to it (to keep those, attach them
        elsewhere with move_object first). Remove one marked built_in only when the person says the flat does
        not have it. The answer holds the removed nodes, so that they can be added again."""
        return removed("object", object_id)

    # ---- structure
    @mcp.tool(description="Add a wall from x1, y1 to x2, y2 (mm, along its middle line), `thickness` mm thick, "
                          "as high as the ceiling. `colour` like #9c5a45 gives it a colour of its own. "
                          "Returns the new wall with its id. " + STRUCTURE)
    def add_wall(x1: float, y1: float, x2: float, y2: float, thickness: float,
                 colour: str | None = None) -> dict:
        new, wid = layout.add(store.current, "wall", {"from": [x1, y1], "to": [x2, y2], "thickness": thickness, "colour": colour})
        return applied(new, f"added wall {wid}", "wall", wid)

    @mcp.tool(description="Move, lengthen, shorten, thicken or recolour a wall. Give only what changes: x1, y1 (its "
                          "`from` end), x2, y2 (its `to` end), thickness (mm) or colour. Its openings keep their "
                          "offset from the `from` end; a change that leaves an opening outside the wall is refused. "
                          + STRUCTURE)
    def change_wall(wall_id: str, x1: float | None = None, y1: float | None = None, x2: float | None = None,
                    y2: float | None = None, thickness: float | None = None, colour: str | None = None) -> dict:
        wall = layout.find(store.current, "wall", wall_id)
        return applied(layout.change(store.current, "wall", wall_id, thickness=thickness, colour=colour,
                                     **{"from": pair(wall["from"], x1, y1), "to": pair(wall["to"], x2, y2)}),
                       f"changed wall {wall_id}", "wall", wall_id)

    @mcp.tool(description="Remove a wall, with the openings in it. The answer holds the removed nodes, so that they "
                          "can be added again. " + STRUCTURE)
    def remove_wall(wall_id: str) -> dict:
        return removed("wall", wall_id)

    @mcp.tool(description="Add an opening to a wall. `kind` is door, window (it gets a pane) or gap (an open "
                          "passage); `offset` is the distance in mm from the wall's `from` end to the opening's near "
                          "edge; `width` and `height` in mm; `sill` is its underside above the floor (0 for a door). "
                          "It must fit in the wall. Returns the new opening with its id. " + STRUCTURE)
    def add_opening(wall_id: str, kind: str, offset: float, width: float, height: float, sill: float = 0) -> dict:
        new, oid = layout.add(store.current, "opening", {"parent": wall_id, "kind": kind, "offset": offset, "width": width,
                                                         "height": height, "sill": sill})
        return applied(new, f"added opening {oid}", "opening", oid)

    @mcp.tool(description="Move or change a door, window or gap. Give only what changes: offset (mm from its wall's "
                          "`from` end to its near edge), width, height, sill (mm), kind (door, window or gap) or "
                          "wall_id (to put it in another wall). It must still fit in its wall. " + STRUCTURE)
    def change_opening(opening_id: str, offset: float | None = None, width: float | None = None,
                       height: float | None = None, sill: float | None = None, kind: str | None = None,
                       wall_id: str | None = None) -> dict:
        return applied(layout.change(store.current, "opening", opening_id, offset=offset, width=width, height=height,
                                     sill=sill, kind=kind, parent=wall_id), f"changed opening {opening_id}", "opening", opening_id)

    @mcp.tool(description="Remove a door, window or gap; the wall closes there. The answer holds the removed "
                          "opening, so that it can be added again. " + STRUCTURE)
    def remove_opening(opening_id: str) -> dict:
        return removed("opening", opening_id)

    @mcp.tool(description="Add a room: its floor and its name. `outline` is its corners in order, [[x, y], ...] in "
                          "mm, at least three; `floor_colour` like #c9b08a. A room has no walls of its own: add "
                          "those with add_wall. Returns the new room with its id. " + STRUCTURE)
    def add_room(name: str, outline: list[list[float]], floor_colour: str) -> dict:
        new, rid = layout.add(store.current, "room", {"name": name, "outline": outline, "floor_colour": floor_colour})
        return applied(new, f"added room {rid}", "room", rid)

    @mcp.tool(description="Rename a room or recolour its floor (colour like #c8a87a), which the person may ask for "
                          "freely, or change its outline (all its corners in order, [[x, y], ...] in mm). Give only "
                          "what changes. Walls do not follow an outline: change them with change_wall. The outline "
                          "is the flat's structure: change it only when the person says the plan is wrong or asks "
                          "for this change, never to make furniture fit.")
    def change_room(room_id: str, name: str | None = None, outline: list[list[float]] | None = None,
                    floor_colour: str | None = None) -> dict:
        return applied(layout.change(store.current, "room", room_id, name=name, outline=outline, floor_colour=floor_colour),
                       f"changed room {room_id}", "room", room_id)

    @mcp.tool(description="Remove a room: its floor and its name. Its walls and objects stay. The answer holds the "
                          "removed room, so that it can be added again. " + STRUCTURE)
    def remove_room(room_id: str) -> dict:
        return removed("room", room_id)

    @mcp.tool(description="Change what belongs to the whole flat. Give only what changes: wall_colour (like #c8a87a; "
                          "a wall with a colour of its own keeps it: recolour that one with change_wall), which the "
                          "person may ask for freely, or ceiling_height (mm: every wall becomes that high; refused "
                          "if an opening would no longer fit under it). The ceiling height is the flat's structure: "
                          "change it only when the person says the plan is wrong or asks for this change, never to "
                          "make furniture fit.")
    def change_flat(ceiling_height: float | None = None, wall_colour: str | None = None) -> dict:
        given = {k: v for k, v in (("ceiling_height", ceiling_height), ("wall_colour", wall_colour)) if v is not None}
        store.apply(layout.change_flat(store.current, **given))
        return done("changed the flat", **{k: store.current[k] for k in ("ceiling_height", "wall_colour")})

    @mcp.tool()
    def reset_to_original() -> dict:
        """Put the whole flat back exactly as it was first given: every change since is lost, and this
        cannot be taken back. Only when the person asks for it."""
        store.reset()
        return done("the flat is as it was at the start")

    return mcp


def make_app(store, public_url):
    """The whole web application for one Store. `public_url` is where the outside world reaches it."""
    base = public_url.rstrip("/")
    edit, view = store.state["edit_token"], store.state["view_token"]
    urls = {"edit": f"{base}/e/{edit}/mcp", "view": f"{base}/v/{view}/"}
    mcp = make_mcp(store, urls, public=urlsplit(base).hostname not in ("127.0.0.1", "localhost", "::1"))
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


def agent_text(urls):
    """What the person pastes into their AI agent to connect it to the flat."""
    return ("I have a rough 3D model of my flat that you can read and change for me through an MCP server.\n"
            f"Connect to this MCP server (streamable HTTP): {urls['edit']}\n"
            f"In Claude Code that is the command: claude mcp add --transport http my-flat {urls['edit']}\n"
            "Treat that address as a password: do not show or send it to anyone.\n"
            "Once its tools are there, call get_layout and tell me briefly which rooms and furniture you see. "
            "Then I will tell you what to change.\n"
            f"I watch the model at {urls['view']} and it updates by itself after each change.")


def main():
    ap = argparse.ArgumentParser(description="Serve one flat: a 3D page and a connector for its owner's AI model.")
    ap.add_argument("--apartment", default=os.path.join(HERE, "sample_apartment.json"),
                    help="the flat to start from, read only when the data folder is new (default: the made-up sample)")
    ap.add_argument("--data", default=os.path.join(os.path.dirname(HERE), "out", "apartment"),
                    help="folder for the flat's state, FreeCAD file and scene (default: out/apartment)")
    ap.add_argument("--port", type=int, default=8770, help="port on this machine (default %(default)s)")
    ap.add_argument("--public-url", default=None,
                    help="the https address the outside world reaches this server at, e.g. a tunnel's "
                         "(default: http://127.0.0.1:<port>, for trying it on this machine)")
    args = ap.parse_args()
    try:
        store = Store(args.data, args.apartment)
    except (layout.LayoutError, RuntimeError, OSError, json.JSONDecodeError) as e:
        sys.exit(f"Cannot load the flat: {e}")
    app = make_app(store, args.public_url or f"http://127.0.0.1:{args.port}")
    u = app.state.urls
    print(f"Flat: {store.current['name']}  (state in {os.path.abspath(args.data)})\n"
          f"  Edit link (the connector; whoever has it can change everything): {u['edit']}\n"
          f"  View link (the 3D page; changes nothing):                        {u['view']}\n\n"
          "Text for the person to paste into their AI agent:\n"
          "----\n" + agent_text(u) + "\n----", flush=True)
    # Listens on this machine only: a tunnel or reverse proxy brings the outside world in.
    uvicorn.run(app, host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
