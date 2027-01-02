#!/usr/bin/env python3
# Checks scene_viewer.py's read-only view (--view) and its page, scene_view.html.
#
#   pixi run python tests/test_scene_view.py
#
# checks the server: the view serves its page and the scene, saves nothing, and answers
# only this machine unless the local network is asked for.
#
#   uv run --no-project --with playwright python tests/test_scene_view.py [--shots FOLDER] [--scene FOLDER]
#
# also opens the page in a browser set up as a phone (once: uv run --no-project --with playwright
# playwright install chromium) and checks that it loads a scene, that a tap on the floor
# walks there and a drag only turns the view, and that the browser's own zoom stays out of
# it. The page takes three.js from cdn.jsdelivr.net, so this part needs the internet.
# --shots saves pictures of the page there; --scene shows that scene (e.g. out/scene) in
# place of the small room this test makes.

import argparse
import contextlib
import io
import json
import math
import os
import struct
import sys
import tempfile
import threading
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scene_viewer
from test_scene_viewer import NEW, request

CAMERA = {"origin": [1.0, 1.5, 1.5], "target": [2.0, 1.5, 1.5], "up": [0.0, 0.0, 1.0], "fov": 66.0}
STEP_M = 0.4  # the page's STEP: a floor this much higher or lower can be stepped on
# A room of 10 x 3 x 2.5 m with a table and a lamp: (label, low corner, high corner, more settings).
ROOM = [
    ("Floor", (0, 0, -0.1), (10, 3, 0), {"color": [0.6, 0.45, 0.3]}),
    ("Ceiling", (0, 0, 2.5), (10, 3, 2.6), {}),
    ("Wall west", (-0.1, 0, 0), (0, 3, 2.5), {}),
    ("Wall east", (10, 0, 0), (10.1, 3, 2.5), {}),
    ("Wall south", (0, -0.1, 0), (10, 0, 2.5), {}),
    ("Wall north", (0, 3, 0), (10, 3.1, 2.5), {}),
    ("Table", (2.6, 0.3, 0.7), (3.6, 1.1, 0.75), {"color": [0.3, 0.2, 0.1], "material": "glossy", "gloss": 20}),
    ("Lamp diffuser", (4.9, 1.4, 2.4), (5.1, 1.6, 2.5), {"luminous_flux": 800, "emit_temperature": 3000}),
]


def write_box(path, low, high):
    """A box as the exporter writes a mesh: a binary PLY in metres."""
    points = [(x, y, z) for x in (low[0], high[0]) for y in (low[1], high[1]) for z in (low[2], high[2])]
    faces = [(0, 1, 3), (0, 3, 2), (4, 6, 7), (4, 7, 5), (0, 4, 5), (0, 5, 1),
             (2, 3, 7), (2, 7, 6), (0, 2, 6), (0, 6, 4), (1, 5, 7), (1, 7, 3)]
    with open(path, "wb") as f:
        f.write(("ply\nformat binary_little_endian 1.0\n"
                 f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
                 f"element face {len(faces)}\nproperty list uchar int vertex_indices\nend_header\n").encode())
        for p in points:
            f.write(struct.pack("<3f", *p))
        for face in faces:
            f.write(struct.pack("<B3i", 3, *face))


def make_scene(folder):
    os.makedirs(os.path.join(folder, "meshes-x"))
    objects = []
    for i, (label, low, high, more) in enumerate(ROOM):
        name = f"meshes-x/mesh_{i:03d}.ply"
        write_box(os.path.join(folder, name), low, high)
        objects.append({"label": label, "ply": name, "color": [0.9, 0.9, 0.85], "material": "matte", **more})
    with open(os.path.join(folder, "scene.json"), "w", encoding="utf-8") as f:
        json.dump({"document": "Test room", "camera": CAMERA, "objects": objects}, f)


def exits(argv):
    """Whether the command line is refused."""
    with contextlib.redirect_stderr(io.StringIO()):
        try:
            scene_viewer.parse_args(argv)
            return False
        except SystemExit:
            return True


def raises(call):
    try:
        call()
        return False
    except ValueError:
        return True


def server_checks(check, folder, port):
    def read(name):
        with open(os.path.join(folder, name), "rb") as f:
            return f.read()

    before = read("scene.json")
    status, body = request(port, "GET", "/")
    check("the view serves its own page", status == 200 and b"Overview" in body and b"Save camera" not in body, f"{status}")
    status, body = request(port, "GET", "/scene/scene.json")
    check("the view serves scene.json", status == 200 and body == before, f"{status}")
    status, body = request(port, "GET", "/scene/meshes-x/mesh_000.ply")
    check("the view serves a mesh", status == 200 and body == read("meshes-x/mesh_000.ply"), f"{status}")
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/scene/meshes-x/mesh_000.ply", timeout=10) as r:
        tag = r.headers["ETag"]
    status, body = request(port, "GET", "/scene/meshes-x/mesh_000.ply", headers={"If-None-Match": tag or ""})
    check("a mesh the browser already has is not sent again", bool(tag) and status == 304 and body == b"", f"{status} {tag}")
    status, body = request(port, "GET", "/scene/meshes-x/mesh_000.ply", headers={"If-None-Match": '"other"'})
    check("a mesh that changed is", status == 200 and body == read("meshes-x/mesh_000.ply"), f"{status}")
    status, body = request(port, "GET", "/scene/../secret.txt")
    check("the view serves nothing beside the scene", status == 404 and b"secret" not in body, f"{status}")

    status, _ = request(port, "POST", "/camera", NEW)
    check("the view refuses the camera save", status == 405 and read("scene.json") == before, f"{status}")
    status, _ = request(port, "POST", "/camera", NEW, {"Origin": f"http://127.0.0.1:{port}"})
    check("the view refuses it from its own page too", status == 405 and read("scene.json") == before, f"{status}")
    for method in ("PUT", "DELETE", "PATCH"):
        status, _ = request(port, method, "/scene/scene.json", NEW)
        check(f"the view takes no {method}", status >= 400 and read("scene.json") == before, f"{status}")
    check("the view leaves the scene folder as it was", sorted(os.listdir(folder)) == ["meshes-x", "scene.json"])

    size = scene_viewer.scene_size(folder)
    meshes = sum(os.path.getsize(os.path.join(folder, "meshes-x", n)) for n in os.listdir(os.path.join(folder, "meshes-x")))
    check("counts what the scene's download is", size["objects"] == len(ROOM) and size["triangles"] == 12 * len(ROOM)
          and size["mesh_bytes"] == meshes and size["image_bytes"] == 0, str(size))

    # The local network: only when asked for, and only for the read-only view.
    args = scene_viewer.parse_args([])
    check("by default: the camera page, this machine only", args.lan is None and args.view is False)
    check("--view alone stays on this machine", scene_viewer.parse_args(["--view"]).lan is None)
    check("--lan without --view is refused", exits(["--lan"]))
    check("--view --lan is taken", scene_viewer.parse_args(["--view", "--lan"]).lan == "auto")
    for read_only in (False, True):
        s = scene_viewer.serve(folder, 0, read_only)
        check(f"a server listens on this machine only (read-only: {read_only})", s.server_address[0] == "127.0.0.1")
        s.server_close()
    check("the camera page can't be opened to the network", raises(lambda: scene_viewer.serve(folder, 0, False, "192.168.1.20")))
    for address in ("0.0.0.0", "8.8.8.8", "127.0.0.1x", "100.64.0.1", "169.254.1.1", "::"):
        check(f"the view can't listen on {address}", raises(lambda: scene_viewer.serve(folder, 0, True, address)))
    check("a home network's address is one to listen on", scene_viewer.lan_address("192.168.1.20") == "192.168.1.20")
    route, scene_viewer.route_interface = scene_viewer.route_interface, lambda: "utun4"
    check("with a VPN on, --lan wants the address named", raises(lambda: scene_viewer.lan_address("auto"))
          and scene_viewer.lan_address("192.168.1.20") == "192.168.1.20")
    scene_viewer.route_interface = route
    status, _ = request(port, "GET", "/", headers={"Host": "192.168.1.20"})
    check("without --lan, a request by a network address is refused", status == 403, f"{status}")
    status, _ = request(port, "GET", "/scene/scene.json", headers={"Host": "evil.example"})
    check("the view refuses another host name", status == 403, f"{status}")

    # A server as --lan makes it answers by its network address and by no other name. Its
    # handler is tried here on this machine's own address: no network is needed.
    handler = scene_viewer.make_handler(folder, True, ("192.168.1.20", "My-Mac.local"))
    lan = scene_viewer.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=lan.serve_forever, daemon=True).start()
    lan_port = lan.server_address[1]
    status, body = request(lan_port, "GET", "/", headers={"Host": f"192.168.1.20:{lan_port}"})
    check("with --lan, the page is served by the network address", status == 200 and b"Overview" in body, f"{status}")
    status, _ = request(lan_port, "GET", "/", headers={"Host": f"my-mac.local:{lan_port}"})
    check("and by this machine's name", status == 200, f"{status}")
    status, _ = request(lan_port, "GET", "/", headers={"Host": "evil.example"})
    check("but not by another name", status == 403, f"{status}")
    status, _ = request(lan_port, "POST", "/camera", NEW, {"Host": f"192.168.1.20:{lan_port}"})
    check("and it saves no camera", status == 405 and read("scene.json") == before, f"{status}")
    lan.shutdown()


def browser_checks(check, sync_playwright, port, shots, own_scene, folder):
    url = f"http://127.0.0.1:{port}/"
    state = "({mode: sceneView.mode, eye: sceneView.eye, looking: sceneView.looking, moving: sceneView.moving})"

    def shot(page, name):
        if shots:
            page.wait_for_timeout(300)
            page.screenshot(path=os.path.join(shots, name))

    with sync_playwright() as p:
        browser = p.chromium.launch(args=["--use-angle=swiftshader", "--enable-unsafe-swiftshader"])
        context = browser.new_context(**p.devices["iPhone 13"])
        page = context.new_page()
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
        page.goto(url)
        try:
            page.wait_for_function("window.sceneView && sceneView.ready", timeout=60000)
            loaded = True
        except Exception as e:  # e.g. three.js not reached
            loaded = False
            errors.append(str(e).splitlines()[0])
        check("the page loads a scene on a phone", loaded and not errors, "; ".join(errors)[:300])
        if not loaded:
            browser.close()
            return
        width, height = page.viewport_size["width"], page.viewport_size["height"]
        touch = context.new_cdp_session(page)

        def drag(points, hold_ms=30):
            """One finger down at the first point, along the others, and up."""
            at = lambda x, y: [{"x": x, "y": y, "id": 1}]
            touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": at(*points[0])})
            for x, y in points[1:]:
                page.wait_for_timeout(hold_ms)
                touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": at(x, y)})
            page.wait_for_timeout(hold_ms)
            touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})

        def settled():
            page.wait_for_function("!sceneView.moving", timeout=5000)
            page.wait_for_timeout(100)
            return page.evaluate(state)

        def moved(a, b):
            return ((a["eye"][0] - b["eye"][0]) ** 2 + (a["eye"][1] - b["eye"][1]) ** 2) ** 0.5

        def floor_spot(page, width, height):
            """A place on the screen that shows the floor at least half a metre from the
            walker and is clear of the buttons: near the middle if it can be. If the walker
            sees no floor (it may have walked up to a cupboard), it turns until it does."""
            find = """([w, h]) => {
                const eye = sceneView.eye;
                for (let fy = 0.78; fy >= 0.45; fy -= 0.03)
                    for (const dx of [0, -0.1, 0.1, -0.2, 0.2, -0.3, 0.3, -0.4, 0.4]) {
                        const at = sceneView.floorAt(w * (0.5 + dx), h * fy);
                        if (at && Math.hypot(at[0] - eye[0], at[1] - eye[1]) > 0.5) return [w * (0.5 + dx), h * fy];
                    }
                return null;
            }"""
            for _ in range(12):
                spot = page.evaluate(find, [width, height])
                if spot:
                    return spot
                drag([(width * 0.3, height * 0.4), (width * 0.5, height * 0.4), (width * 0.7, height * 0.4)])
                page.wait_for_timeout(100)
            return None

        check("it starts in the overview, with the panel shut",
              page.evaluate("sceneView.mode") == "overview" and not page.is_visible("#panel"))
        check("the title is the document's", page.title() == page.evaluate("fetch('scene/scene.json').then(r => r.json()).then(d => d.document)"))
        for name in ("#walk", "#overview", "#info"):
            box = page.locator(name).bounding_box()
            check(f"{name} is thumb-sized and on the screen", box["width"] >= 44 and box["height"] >= 44 and box["x"] >= 0
                  and box["y"] >= 0 and box["x"] + box["width"] <= width and box["y"] + box["height"] <= height, str(box))
        shot(page, "overview_portrait.png")

        start = settled()
        if own_scene:
            page.touchscreen.tap(width / 2, height / 2)  # the middle of the floor
            dot = settled()
            check("a tap on a floor in the overview puts the walker there", dot["mode"] == "overview"
                  and abs(dot["eye"][0] - 5) < 0.4 and abs(dot["eye"][1] - 1.5) < 0.4 and abs(dot["eye"][2] - 1.6) < 0.01, str(dot))
            on_table = page.evaluate("""([w, h]) => {
                for (let y = h * 0.2; y < h * 0.7; y += 4)
                    for (let x = 4; x < w; x += 4) {
                        const at = sceneView.floorAt(x, y);
                        if (at && at[0] > 2.7 && at[0] < 3.5 && at[1] > 0.4 && at[1] < 1.0) return at;
                    }
                return null;
            }""", [width, height])
            check("a tap on the table means the floor under it", on_table is not None and abs(on_table[2]) < 0.01, str(on_table))
        drag([(width / 2, height / 2), (width / 2 + 40, height / 2), (width / 2 + 120, height / 2)])
        turned = settled()
        check("a drag in the overview moves no walker", moved(turned, settled()) == 0 and turned["mode"] == "overview")

        page.tap("#info")
        check("the i button opens the panel", page.is_visible("#panel"))
        shot(page, "panel_portrait.png")
        page.tap("#info")
        check("and shuts it again", not page.is_visible("#panel"))

        page.tap("#walk")
        before = settled()
        check("the Walk button switches to walking at eye height", before["mode"] == "walk" and not page.is_visible("#cutrow")
              and (not own_scene or abs(before["eye"][2] - 1.6) < 0.01), str(before))
        shot(page, "walk_portrait.png")
        spot = floor_spot(page, width, height)
        check("the walker sees a floor to tap", spot is not None)
        page.touchscreen.tap(*(spot or (width / 2, height * 0.8)))
        after = settled()
        check("a tap on the floor walks there", moved(before, after) > 0.3 and abs(after["eye"][2] - before["eye"][2]) < STEP_M,
              f"{before} -> {after}")
        shot(page, "walk_after_tap_portrait.png")

        drag([(width / 2, height * 0.5), (width / 2 + 30, height * 0.5), (width / 2 + 90, height * 0.52), (width / 2 + 150, height * 0.55)])
        looked = settled()
        check("a drag turns the view and walks nowhere", moved(after, looked) == 0 and looked["looking"][0] > after["looking"][0] + 0.2,
              f"{after} -> {looked}")
        send = """([x, y, moves]) => { for (const [type, dx, buttons] of moves) document.querySelector("canvas").dispatchEvent(
            new PointerEvent(type, { pointerId: 1, pointerType: "mouse", isPrimary: true, button: 0, buttons, clientX: x + dx, clientY: y, bubbles: true })); }"""
        page.evaluate(send, [width / 2, height * 0.5, [["pointerdown", 0, 1], ["pointermove", 60, 1]]])
        held = settled()
        page.evaluate(send, [width / 2, height * 0.5, [["pointermove", 200, 0], ["pointermove", 300, 0]]])  # the button let go out of sight
        check("a drag whose button was let go out of the page's sight ends at the next move",
              held["looking"][0] > looked["looking"][0] and settled()["looking"] == held["looking"], f"{looked} -> {held} -> {settled()}")
        page.touchscreen.tap(width / 2, height * 0.15)  # not the floor
        check("a tap on something else walks nowhere", moved(looked, settled()) == 0)
        spot = floor_spot(page, width, height)
        x, y = spot or (width / 2, height * 0.8)
        looked = settled()  # finding the floor may have turned the view
        drag([(x, y), (x + 3, y + 2)])  # a finger is never quite still
        shaky = settled()
        check("a tap with a shaky finger is still a tap", moved(looked, shaky) > 0.2 and shaky["looking"] == looked["looking"],
              f"at {spot}: {looked} -> {shaky}")

        # Two fingers apart, as to zoom the page.
        two = lambda d: [{"x": width / 2 - d, "y": height / 2, "id": 1}, {"x": width / 2 + d, "y": height / 2, "id": 2}]
        touch.send("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": two(30)})
        for d in (50, 80, 110, 140):
            page.wait_for_timeout(30)
            touch.send("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": two(d)})
        touch.send("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
        pinched = settled()
        check("two fingers don't zoom the page, walk or turn", page.evaluate("visualViewport.scale") == 1
              and page.evaluate("[scrollX, scrollY]") == [0, 0] and moved(shaky, pinched) == 0
              and pinched["looking"] == shaky["looking"], str(page.evaluate("visualViewport.scale")))

        status = page.evaluate("""fetch('camera', {method: 'POST', headers: {'Content-Type': 'application/json'},
            body: JSON.stringify({origin: [0, 0, 1], target: [1, 0, 1], up: [0, 0, 1], fov: 50})}).then(r => r.status)""")
        check("the page can't save a camera", status == 405, str(status))
        check("the page has no save button and no field to type in", page.locator("text=Save").count() == 0
              and page.locator("input:not([type=range])").count() == 0)

        page.tap("#overview")
        back = settled()
        check("the Overview button switches back, the walker staying where it went",
              back["mode"] == "overview" and moved(back, pinched) == 0 and page.is_visible("#cutrow"))

        if own_scene:  # the scene is exported again while the page is open
            path = os.path.join(folder, "scene.json")
            with open(path, encoding="utf-8") as f:
                first = f.read()
            again = json.loads(first)
            again["document"] = "<b>Changed</b> room"
            again["objects"] = again["objects"][:-1]
            with open(path + ".new", "w", encoding="utf-8") as f:
                json.dump(again, f)
            os.replace(path + ".new", path)
            try:
                page.wait_for_function("sceneView.changes === 1", timeout=10000)
            except Exception:
                pass
            now = settled()
            check("a scene exported again shows without a reload, the walker staying where it is",
                  page.evaluate("sceneView.changes") == 1 and page.title() == "<b>Changed</b> room" and moved(now, back) == 0
                  and now["looking"] == back["looking"] and page.locator("#count").text_content() == f"{len(again['objects'])} objects"
                  and page.locator("#title b").count() == 0, f"{page.title()} {page.evaluate('sceneView.changes')} {moved(now, back)} {now['looking']} {back['looking']} "
                  f"{page.locator('#count').text_content()!r} {page.locator('#title b').count()}")
            with open(path, "w", encoding="utf-8") as f:
                f.write(first)
            page.wait_for_function("sceneView.changes === 2", timeout=10000)

            # The same scene with a look on it (docs/look-format.md): finishes, the sun's side, a ground outside.
            seen = "({floor: sceneView.patterned('Floor'), table: sceneView.patterned('Table'), outside: sceneView.outside, sun: sceneView.sun})"
            page.tap("#walk")
            page.wait_for_timeout(300)
            plain = page.evaluate(seen)
            check("a scene without a look is plain: no pattern, nothing outside, the sun in the south-east",
                  not plain["floor"] and plain["outside"] == 0 and plain["sun"][0] > 0 > plain["sun"][1], str(plain))
            dressed = json.loads(first)
            dressed.update(sun_from=[0, 2], ground=0.35)
            for obj in dressed["objects"]:
                obj.update({"Floor": {"finish": "boards"}, "Table": {"finish": "no such finish"}}.get(obj["label"], {}))
            with open(path + ".new", "w", encoding="utf-8") as f:
                json.dump(dressed, f)
            os.replace(path + ".new", path)
            page.wait_for_function("sceneView.changes === 3 && sceneView.outside > 0", timeout=10000)
            walking = page.evaluate(seen)
            check("a finish gives a thing its pattern, and one the page has not is plain paint", walking["floor"] and not walking["table"], str(walking))
            sx, sy, sz = walking["sun"]
            check("the sun stands on the side the scene says, 35 degrees up", abs(sx) < 1e-6 and sy > 0 and abs(sz / sy - 0.7) < 1e-6, str(walking["sun"]))
            page.tap("#overview")
            page.wait_for_function("sceneView.outside === 0", timeout=5000)
            check("with a ground, a walker sees what is outside and the overview does not", walking["outside"] > 0 and page.evaluate("sceneView.outside") == 0)
            with open(path, "w", encoding="utf-8") as f:
                f.write(first)
            page.wait_for_function("sceneView.changes === 4", timeout=10000)

            # A camera that looks at a wall a metre ahead: the 10 m room lies behind it, to the east.
            walled = json.loads(first)
            walled["camera"] = {**CAMERA, "target": [0.0, 1.5, 1.5]}
            with open(path, "w", encoding="utf-8") as f:
                json.dump(walled, f)
            fresh = context.new_page()
            fresh.goto(url)
            fresh.wait_for_function("window.sceneView && sceneView.ready", timeout=60000)
            yaw = fresh.evaluate("sceneView.looking[0]")
            check("a walk that would start facing a wall starts turned to the open room", math.cos(yaw) > 0.9, str(yaw))
            fresh.close()
            with open(path, "w", encoding="utf-8") as f:
                f.write(first)
        context.close()

        # The phone held sideways.
        context = browser.new_context(**p.devices["iPhone 13 landscape"])
        page = context.new_page()
        page.goto(url)
        page.wait_for_function("window.sceneView && sceneView.ready", timeout=60000)
        width, height = page.viewport_size["width"], page.viewport_size["height"]
        touch = context.new_cdp_session(page)
        boxes = {name: page.locator(name).bounding_box() for name in ("#modes", "#cutrow", "#info")}
        inside = all(b["x"] >= 0 and b["y"] >= 0 and b["x"] + b["width"] <= width and b["y"] + b["height"] <= height for b in boxes.values())
        a, b = boxes["#modes"], boxes["#cutrow"]
        apart = a["x"] + a["width"] <= b["x"] or b["x"] + b["width"] <= a["x"] or a["y"] + a["height"] <= b["y"] or b["y"] + b["height"] <= a["y"]
        check("sideways, the buttons are on the screen and apart", inside and apart, str(boxes))
        shot(page, "overview_landscape.png")
        page.tap("#walk")
        spot = floor_spot(page, width, height)
        before = page.evaluate(state)
        page.touchscreen.tap(*(spot or (width / 2, height * 0.8)))
        page.wait_for_timeout(200)
        check("sideways, a tap on the floor walks there", moved(before, settled()) > 0.3)
        shot(page, "walk_landscape.png")
        browser.close()


def main():
    ap = argparse.ArgumentParser(description="Check scene_viewer.py --view and its page.")
    ap.add_argument("--shots", help="folder for pictures of the page in the phone browser")
    ap.add_argument("--scene", help="scene folder for the browser checks (default: a small room made here)")
    args = ap.parse_args()
    failures = []

    def check(what, ok, detail=""):
        print(("ok    " if ok else "FAIL  ") + what + (f": {detail}" if detail and not ok else ""))
        if not ok:
            failures.append(what)

    with tempfile.TemporaryDirectory() as top:
        folder = os.path.join(top, "scene")
        make_scene(folder)
        with open(os.path.join(top, "secret.txt"), "w") as f:  # beside the scene, not in it
            f.write("secret")
        server = scene_viewer.serve(folder, 0, read_only=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        server_checks(check, folder, server.server_address[1])

        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            print("skip  the page in a phone browser (uv run --no-project --with playwright python tests/test_scene_view.py)")
        else:
            shown = server
            if args.scene:
                shown = scene_viewer.serve(args.scene, 0, read_only=True)
                threading.Thread(target=shown.serve_forever, daemon=True).start()
            if args.shots:
                os.makedirs(args.shots, exist_ok=True)
            browser_checks(check, sync_playwright, shown.server_address[1], args.shots, not args.scene, folder)
            if shown is not server:
                shown.shutdown()
        server.shutdown()

    if failures:
        sys.exit(f"{len(failures)} failed")
    print("all passed")


if __name__ == "__main__":
    main()
