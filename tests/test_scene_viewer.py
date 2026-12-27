#!/usr/bin/env python3
# Checks scene_viewer.py's server: it serves the page and the scene's files and nothing
# else, and "save camera" changes only the camera in scene.json and refuses bad input.
#
#   pixi run python tests/test_scene_viewer.py

import http.client
import json
import os
import sys
import tempfile
import threading

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import scene_viewer

CAMERA = {"origin": [0.0, -0.68, 1.52], "target": [1.0, -0.4, 1.45], "up": [0.0, 0.0, 1.0], "fov": 66.0}
NEW = {"origin": [0.5, 0.25, 1.6], "target": [1.5, 0.25, 1.6], "up": [0, 0, 1], "fov": 50}
OBJECTS = [{"label": "Seinad", "ply": "meshes-x/mesh_000.ply", "color": [1, 1, 1], "material": "matte"}]


def request(port, method, path, body=None, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    headers = dict(headers or {})
    if body is not None and not isinstance(body, bytes):
        body = json.dumps(body).encode()
        headers.setdefault("Content-Type", "application/json")
    conn.request(method, path, body=body, headers=headers)
    r = conn.getresponse()
    data = r.read()
    conn.close()
    return r.status, data


def main():
    failures = []

    def check(what, ok, detail=""):
        print(("ok    " if ok else "FAIL  ") + what + (f": {detail}" if detail and not ok else ""))
        if not ok:
            failures.append(what)

    with tempfile.TemporaryDirectory() as top:
        folder = os.path.join(top, "scene")
        os.makedirs(os.path.join(folder, "meshes-x"))
        with open(os.path.join(folder, "scene.json"), "w", encoding="utf-8") as f:
            json.dump({"document": "Test", "camera": CAMERA, "objects": OBJECTS}, f)
        with open(os.path.join(folder, "meshes-x", "mesh_000.ply"), "wb") as f:
            f.write(b"ply\n")
        with open(os.path.join(top, "secret.txt"), "w") as f:  # beside the scene, not in it
            f.write("secret")

        server = scene_viewer.serve(folder, 0)
        port = server.server_address[1]
        threading.Thread(target=server.serve_forever, daemon=True).start()

        def scene():
            with open(os.path.join(folder, "scene.json"), encoding="utf-8") as f:
                return json.load(f)

        status, body = request(port, "GET", "/")
        check("serves the page", status == 200 and b"Save camera" in body, f"{status}")
        status, body = request(port, "GET", "/scene/scene.json")
        check("serves scene.json", status == 200 and json.loads(body)["camera"] == CAMERA, f"{status}")
        status, body = request(port, "GET", "/scene/meshes-x/mesh_000.ply")
        check("serves a mesh", status == 200 and body == b"ply\n", f"{status}")
        for path in ("/scene/../secret.txt", "/scene/%2e%2e/secret.txt", "/secret.txt", "/scene/"):
            status, body = request(port, "GET", path)
            check(f"does not serve {path}", status == 404 and b"secret" not in body, f"{status}")

        status, body = request(port, "POST", "/camera", NEW)
        check("saves a camera", status == 200 and scene()["camera"] == scene_viewer.check_camera(NEW), f"{status} {body!r}")
        check("saving keeps the rest of scene.json", scene()["objects"] == OBJECTS and scene()["document"] == "Test")
        check("leaves no temporary file", sorted(os.listdir(folder)) == ["meshes-x", "scene.json"], str(os.listdir(folder)))

        bad = {
            "a missing target": {k: v for k, v in NEW.items() if k != "target"},
            "two numbers": {**NEW, "origin": [0, 1]},
            "a text number": {**NEW, "origin": [0, 1, "2"]},
            "infinity": b'{"origin": [0, 1, Infinity], "target": [1, 1, 1], "up": [0, 0, 1], "fov": 50}',
            "fov 0": {**NEW, "fov": 0},
            "fov 180": {**NEW, "fov": 180},
            "eye at the target": {**NEW, "target": NEW["origin"]},
            "up without length": {**NEW, "up": [0, 0, 0]},
            "a list": [1, 2, 3],
            "no JSON": b"not json",
        }
        before = scene()
        for what, body in bad.items():
            status, _ = request(port, "POST", "/camera", body, {"Content-Type": "application/json"})
            check(f"refuses {what}", status == 400 and scene() == before, f"{status}")

        status, _ = request(port, "POST", "/camera", NEW, {"Origin": "https://example.com"})
        check("refuses another site's page", status == 403 and scene() == before, f"{status}")
        status, _ = request(port, "POST", "/camera", NEW, {"Origin": f"http://127.0.0.1:{port}"})
        check("accepts its own page", status == 200, f"{status}")
        status, _ = request(port, "POST", "/camera", NEW, {"Host": "evil.example"})
        check("refuses another host name (POST)", status == 403, f"{status}")
        status, _ = request(port, "GET", "/scene/scene.json", headers={"Host": "evil.example"})
        check("refuses another host name (GET)", status == 403, f"{status}")
        status, _ = request(port, "POST", "/camera", json.dumps(NEW).encode(), {"Content-Type": "text/plain"})
        check("refuses a form-style post", status == 415, f"{status}")
        status, _ = request(port, "POST", "/camera", b"x" * 5000, {"Content-Type": "application/json"})
        check("refuses a large body", status == 413, f"{status}")
        status, _ = request(port, "POST", "/other", NEW)
        check("has no other POST path", status == 404, f"{status}")

        server.shutdown()

    if failures:
        sys.exit(f"{len(failures)} failed")
    print("all passed")


if __name__ == "__main__":
    main()
