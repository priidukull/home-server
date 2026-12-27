#!/usr/bin/env python3
# Walk through an exported scene in the browser and set the render camera from there.
#
#   pixi run python scene_viewer.py [scene folder] [--port 8765]
#
# Serves scene_viewer.html and the scene folder (default out/scene) on this machine only.
# "Save camera" in the page writes the camera into the scene's scene.json, where
# luxcore_render.py reads it. The next export replaces scene.json, camera included: the
# page shows the camera in FreeCAD's millimetres so it can be set in the model too.
#
#   pixi run python scene_viewer.py [scene folder] --view [--lan [ADDRESS]]
#
# --view serves scene_view.html instead: a page to look at the model (an overview from above
# and a walk through it), also on a phone. Nothing can be saved in this mode: the server
# takes no POST. With --lan it also listens on this machine's address in the local network,
# so a phone on the same Wi-Fi can open it. Without --lan it answers this machine only.

import argparse
import ipaddress
import json
import math
import mimetypes
import os
import re
import socket
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlsplit

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE = os.path.join(HERE, "scene_viewer.html")
VIEW_PAGE = os.path.join(HERE, "scene_view.html")  # the read-only page
LOCAL_HOSTS = ("127.0.0.1", "localhost", "[::1]")
MAX_BODY = 4096  # a camera is a few numbers
FOV_RANGE = (1.0, 170.0)  # degrees


def check_camera(data):
    """The camera to store, from what the page sent. Raises ValueError saying what is wrong."""
    if not isinstance(data, dict):
        raise ValueError("camera must be an object")
    camera = {}
    for key in ("origin", "target", "up"):
        v = data.get(key)
        if (not isinstance(v, list) or len(v) != 3
                or not all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(x) for x in v)):
            raise ValueError(f"camera.{key} must be three finite numbers")
        camera[key] = [float(x) for x in v]
    fov = data.get("fov")
    if not isinstance(fov, (int, float)) or isinstance(fov, bool) or not FOV_RANGE[0] <= fov <= FOV_RANGE[1]:
        raise ValueError(f"camera.fov must be a number from {FOV_RANGE[0]:g} to {FOV_RANGE[1]:g} degrees")
    camera["fov"] = float(fov)
    if math.dist(camera["origin"], camera["target"]) < 1e-9:
        raise ValueError("camera.origin and camera.target are the same point")
    if math.hypot(*camera["up"]) < 1e-9:
        raise ValueError("camera.up has no length")
    return camera


def save_camera(folder, camera):
    """Put the camera into the folder's scene.json, leaving the rest as it is."""
    path = os.path.join(folder, "scene.json")
    with open(path, encoding="utf-8") as f:
        scene = json.load(f)
    scene["camera"] = camera
    tmp = path + ".camera.new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(scene, f, indent=1)
    os.replace(tmp, path)  # the scene file is never half written


TUNNELS = ("utun", "tun", "tap", "ppp", "ipsec", "wg", "tailscale", "zt")  # interfaces of a VPN, not of a local network


def route_interface():
    """The network interface this machine's default route uses (as macOS tells it), or None
    if that can't be told."""
    try:
        out = subprocess.run(["route", "-n", "get", "192.0.2.1"], capture_output=True, text=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r"interface:\s*(\S+)", out)
    return found.group(1) if found else None


def lan_address(given="auto"):
    """This machine's address in the local network (the given one, or with "auto" the one
    its default route uses). Raises ValueError if it is not a private address: this server
    is for the local network, never the internet."""
    if given == "auto":
        # With a VPN on, the default route is the VPN's, often with a private address too:
        # listening there would show the model to the VPN and not to the Wi-Fi.
        via = route_interface()
        if via and via.startswith(TUNNELS):
            raise ValueError(f"this machine's network traffic goes through a VPN ({via}); "
                             "give this machine's Wi-Fi address: --lan ADDRESS")
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.connect(("192.0.2.1", 9))  # sends nothing: it only asks which address the route would use
            given = s.getsockname()[0]
        except OSError:
            raise ValueError("this machine has no network address (is Wi-Fi on?)")
        finally:
            s.close()
    try:
        ip = ipaddress.ip_address(given)
    except ValueError:
        raise ValueError(f"{given} is not an IP address")
    if ip.version != 4 or not ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_unspecified:
        raise ValueError(f"{given} is not an address in a local network (such as 192.168.x.x or 10.x.x.x)")
    return str(ip)


def scene_size(folder):
    """What a browser downloads for the scene: the bytes of its meshes and of its images,
    and the triangles in the meshes."""
    with open(os.path.join(folder, "scene.json"), encoding="utf-8") as f:
        objects = json.load(f)["objects"]
    size = {"objects": len(objects), "triangles": 0, "mesh_bytes": 0, "image_bytes": 0}
    for name in {o["ply"] for o in objects}:
        path = os.path.join(folder, name)
        size["mesh_bytes"] += os.path.getsize(path)
        with open(path, "rb") as f:
            header = f.read(2048).split(b"end_header")[0]
        for line in header.splitlines():
            if line.startswith(b"element face "):
                size["triangles"] += int(line.split()[2])
    for name in {o["texture"] for o in objects if o.get("texture")}:  # the page shows no other image
        size["image_bytes"] += os.path.getsize(os.path.join(folder, name))
    return size


def make_handler(folder, read_only=False, hosts=LOCAL_HOSTS):
    folder = os.path.realpath(folder)
    hosts = tuple(h.lower() for h in hosts)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):  # quiet: the page asks for many meshes
            pass

        def local(self):
            """Whether the request names this machine and comes from it or from the local
            network. Another name is a rebound DNS name."""
            host = (self.headers.get("Host") or "").rsplit(":", 1)[0]
            near = ipaddress.ip_address(self.client_address[0]).is_private  # also this machine itself
            return near and host.lower() in hosts

        def reply(self, status, body, content_type="application/json", tag=None):
            if isinstance(body, (dict, list)):
                body = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            if tag:  # the browser may keep the file, but asks each time whether it changed
                self.send_header("Cache-Control", "no-cache")
                self.send_header("ETag", tag)
            else:
                self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            if not self.local():
                return self.reply(403, {"error": "this machine only"})
            path = unquote(urlsplit(self.path).path)
            if path == "/":
                with open(VIEW_PAGE if read_only else PAGE, "rb") as f:  # read each time: an edit shows on reload
                    return self.reply(200, f.read(), "text/html; charset=utf-8")
            if path.startswith("/scene/"):
                target = os.path.realpath(os.path.join(folder, path[len("/scene/"):]))
                if os.path.commonpath([folder, target]) == folder and os.path.isfile(target):
                    kind = mimetypes.guess_type(target)[0] or "application/octet-stream"
                    # A reload doesn't download the meshes again: only the files that changed
                    # (by their time and size) are sent, so a re-export still shows at once.
                    info = os.stat(target)
                    tag = f'"{info.st_mtime_ns:x}-{info.st_size:x}"'
                    if self.headers.get("If-None-Match") == tag:
                        return self.reply(304, b"", kind, tag)
                    with open(target, "rb") as f:
                        return self.reply(200, f.read(), kind, tag)
            self.reply(404, {"error": "not found"})

        def do_POST(self):
            if read_only:
                return self.reply(405, {"error": "read-only: nothing can be saved here"})
            if not self.local():
                return self.reply(403, {"error": "this machine only"})
            # A page of another site can post here too; the browser then names that site.
            origin = self.headers.get("Origin")
            if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                return self.reply(403, {"error": "only this page may save the camera"})
            if urlsplit(self.path).path != "/camera":
                return self.reply(404, {"error": "not found"})
            if (self.headers.get("Content-Type") or "").split(";")[0].strip() != "application/json":
                return self.reply(415, {"error": "send JSON"})
            try:
                length = int(self.headers.get("Content-Length") or "")
            except ValueError:
                return self.reply(411, {"error": "Content-Length needed"})
            if not 0 < length <= MAX_BODY:
                return self.reply(413, {"error": "body too large"})
            try:
                camera = check_camera(json.loads(self.rfile.read(length)))
            except ValueError as e:  # also what json.loads raises
                return self.reply(400, {"error": str(e)})
            save_camera(folder, camera)
            self.reply(200, {"saved": camera})

    return Handler


def serve(folder, port, read_only=False, address=None):
    """A server for the folder. Port 0 picks a free one. read_only: the page to look at the
    model, and no saving. address: None for this machine only; else this machine's address
    in the local network to listen on ("auto" finds it, see lan_address), which only a
    read-only server may."""
    if address is None:
        return ThreadingHTTPServer(("127.0.0.1", port), make_handler(folder, read_only))
    if not read_only:
        raise ValueError("only the read-only view may be opened to the local network")
    address = lan_address(address)
    return ThreadingHTTPServer((address, port), make_handler(folder, True, (address, socket.gethostname())))


def parse_args(argv=None):
    ap = argparse.ArgumentParser(description="Walk through an exported scene in the browser.")
    ap.add_argument("scene", nargs="?", default=os.path.join(HERE, "out", "scene"),
                    help="folder with scene.json, as written by freecad_export_cli.py (default: out/scene)")
    ap.add_argument("--port", type=int, default=8765, help="port on this machine (default 8765)")
    ap.add_argument("--view", action="store_true",
                    help="read-only: a page to look at the model (overview and walk), with no camera to save")
    ap.add_argument("--lan", nargs="?", const="auto", metavar="ADDRESS",
                    help="with --view: also answer devices in the local network (e.g. a phone on the same "
                         "Wi-Fi), on this machine's address there, or on ADDRESS if it has several. "
                         "Off unless given")
    args = ap.parse_args(argv)
    if args.lan and not args.view:
        ap.error("--lan needs --view: only the read-only view may be opened to the local network")
    return args


def main():
    args = parse_args()
    if not os.path.isfile(os.path.join(args.scene, "scene.json")):
        sys.exit(f"No scene.json in {args.scene}. Export a model first (freecad_export_cli.py).")
    server = serve(args.scene, args.port, args.view)
    port = server.server_address[1]
    print(f"Scene {os.path.abspath(args.scene)}")
    if args.view:
        size = scene_size(args.scene)
        print(f"  {size['objects']} objects, {size['triangles']} triangles; to download: "
              f"meshes {size['mesh_bytes'] / 1e6:.1f} MB, images {size['image_bytes'] / 1e6:.1f} MB")
    print(f"Open http://127.0.0.1:{port}/  (Ctrl+C stops)", flush=True)
    if args.lan:
        try:
            lan = serve(args.scene, port, read_only=True, address=args.lan)
        except (ValueError, OSError) as e:
            sys.exit(f"--lan: {e}")
        threading.Thread(target=lan.serve_forever, daemon=True).start()
        print(f"On a phone on the same Wi-Fi: http://{lan.server_address[0]}:{port}/\n"
              "  Read-only, and only while this runs. Anyone on this network can open it.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
