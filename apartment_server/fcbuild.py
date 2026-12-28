"""Build the FreeCAD model of a flat (layout.py's data) and the scene folder the page shows.

build(apartment, fcstd_path, scene_folder) writes the .FCStd and exports it with
freecad_export_cli.py, as scene_view.html and luxcore_render.py read it.
FreeCAD runs inside this process, without its window, so the colours and the camera that
FreeCAD keeps in a file's GUI part are written into the .FCStd here (GuiDocument.xml and
one ShapeAppearance file per object, as FreeCAD 1.x saves them). freecad_export_cli.py
reads the same data, so the file exports and renders like one saved from FreeCAD.
"""

import contextlib
import io
import math
import os
import re
import struct
import threading
import zipfile
from xml.sax.saxutils import quoteattr

import freecad_export_cli  # finds FreeCAD's library folder, or says how to
import FreeCAD as App
import Part

from . import layout

FLOOR_THICKNESS = 100.0
GLASS_THICKNESS = 20.0
GLASS = ("#bcd9e8", 0.7)  # colour and transparency of a window pane
TOLERANCE = 2.0  # mm, tessellation for the page
EYE = 1600.0  # mm above the floor: where the saved view stands
NOT_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")  # characters no XML file can hold
_lock = threading.Lock()  # FreeCAD's documents are not for several threads at once


def _solid(part, w, d, h):
    """One part of an object (layout.SHAPES) in the object's own frame: x across (-w/2..w/2),
    y from front (-d/2) to back, z from 0."""
    at = lambda x, y, z: App.Vector((x - 0.5) * w, (y - 0.5) * d, z * h)
    if part["shape"] == "box":
        (x0, y0, z0), (x1, y1, z1) = part["from"], part["to"]
        return Part.makeBox((x1 - x0) * w, (y1 - y0) * d, (z1 - z0) * h, at(x0, y0, z0))
    radius = part["radius"] * min(w, d)
    if part["shape"] == "cylinder":
        return Part.makeCylinder(radius, (part["top"] - part["bottom"]) * h, at(*part["centre"], part["bottom"]))
    return Part.makeSphere(radius, at(*part["centre"]))


def object_shape(obj: layout.Placed):
    """An object's shape in the flat: its parts, turned and put in place. `obj` is as it stands
    there (layout.placed)."""
    shape = Part.makeCompound([_solid(p, *obj["size"]) for p in layout.parts_of(obj)])
    shape.Placement = App.Placement(App.Vector(obj["position"][0], obj["position"][1], obj["elevation"]),
                                    App.Rotation(App.Vector(0, 0, 1), obj["rotation"]))
    return shape


def wall_shapes(wall: layout.Wall, openings: list[layout.Opening], height: layout.Mm):
    """(the wall with its openings cut out, [window panes])."""
    (x1, y1), (x2, y2) = wall["from"], wall["to"]
    length, t = layout.wall_length(wall), wall["thickness"]
    # In the wall's own frame: x along it, y across. Half a thickness longer at each end,
    # so that walls meeting at a corner fill it.
    shape = Part.makeBox(length + t, t, height, App.Vector(-t / 2, -t / 2, 0))
    panes = []
    for o in openings:
        shape = shape.cut(Part.makeBox(o["width"], t + 2, o["height"], App.Vector(o["offset"], -t / 2 - 1, o["sill"])))
        if o["kind"] == "window":
            panes.append(Part.makeBox(o["width"], GLASS_THICKNESS, o["height"],
                                      App.Vector(o["offset"], -GLASS_THICKNESS / 2, o["sill"])))
    place = App.Placement(App.Vector(x1, y1, 0), App.Rotation(App.Vector(0, 0, 1), math.degrees(math.atan2(y2 - y1, x2 - x1))))
    for s in [shape] + panes:
        s.Placement = place
    return shape, panes


def floor_shape(room: layout.Room):
    pts = [App.Vector(x, y, -FLOOR_THICKNESS) for x, y in room["outline"]]
    return Part.Face(Part.makePolygon(pts + [pts[0]])).extrude(App.Vector(0, 0, FLOOR_THICKNESS))


def _rgb(colour):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5))


def _label(text, fallback):
    """A label as FreeCAD's file can hold it. A label is any text; the file is XML."""
    return NOT_XML.sub("", text).strip() or fallback


def _camera(apartment):
    """A perspective view as FreeCAD stores one: standing in the first room at eye height,
    looking towards the middle of the flat. The page's walk starts there."""
    x1, y1, x2, y2 = layout.bounds(apartment)
    rooms = layout.nodes(apartment, "room")
    centre = App.Vector((x1 + x2) / 2, (y1 + y2) / 2, EYE)
    origin = centre
    if rooms:
        outline = rooms[0]["outline"]
        origin = App.Vector(sum(p[0] for p in outline) / len(outline), sum(p[1] for p in outline) / len(outline), EYE)
    back = origin - centre  # a camera looks along its own -z
    back = back.normalize() if back.Length > 1 else App.Vector(0, -1, 0)
    right = App.Vector(0, 0, 1).cross(back).normalize()
    up = back.cross(right)
    rot = App.Rotation(App.Matrix(right.x, up.x, back.x, 0, right.y, up.y, back.y, 0, right.z, up.z, back.z, 0, 0, 0, 0, 1))
    a, dist = rot.Axis, max(x2 - x1, y2 - y1)
    return ("#Inventor V2.1 ascii\n\n\nPerspectiveCamera {\n  viewportMapping ADJUST_CAMERA\n"
            f"  position {origin.x:.3f} {origin.y:.3f} {origin.z:.3f}\n"
            f"  orientation {a.x:.7f} {a.y:.7f} {a.z:.7f}  {rot.Angle:.7f}\n"
            f"  nearDistance {dist * 0.01:.3f}\n  farDistance {dist * 4:.3f}\n  aspectRatio 1\n"
            f"  focalDistance {dist:.3f}\n  heightAngle 0.78539819\n\n}}\n")


def _write_gui(path, looks, camera):
    """Add FreeCAD's GUI part to a file saved without it: each object's colour, and the view."""
    # FreeCAD reads a file's parts in the order they are stored: GuiDocument.xml first, then
    # the files it names, in the order it names them.
    providers, files = [], []
    for n, (name, (colour, transparency)) in enumerate(looks.items()):
        r, g, b = _rgb(colour)
        packed = lambda v: (v[0] << 24) | (v[1] << 16) | (v[2] << 8) | 255
        fname = "ShapeAppearance" + (str(n) if n else "")
        # count; ambient, diffuse, specular, emissive; shininess, transparency; then the
        # material's image, image path and uuid as three empty strings (format version 3)
        files.append((fname, struct.pack("<I4I2f3I", 1, packed((85, 85, 85)), packed((r, g, b)), packed((136, 136, 136)),
                                         packed((0, 0, 0)), 0.9, transparency, 0, 0, 0)))
        providers.append(
            f'<ViewProvider name={quoteattr(name)} expanded="0"><Properties Count="3" TransientCount="0">'
            f'<Property name="ShapeAppearance" type="App::PropertyMaterialList" status="1"><MaterialList file="{fname}" version="3"/></Property>'
            f'<Property name="Transparency" type="App::PropertyPercent" status="1"><Integer value="{round(transparency * 100)}"/></Property>'
            '<Property name="Visibility" type="App::PropertyBool" status="1"><Bool value="true"/></Property>'
            "</Properties></ViewProvider>")
    with zipfile.ZipFile(path, "a", zipfile.ZIP_DEFLATED) as z:
        z.writestr("GuiDocument.xml",
                   "<?xml version='1.0' encoding='utf-8'?>\n<Document SchemaVersion=\"1\">\n"
                   f'<ViewProviderData Count="{len(providers)}">\n' + "\n".join(providers) + "\n</ViewProviderData>\n"
                   f"<Camera settings={quoteattr(camera)}/>\n</Document>\n")
        for fname, data in files:
            z.writestr(fname, data)


def build(apartment: layout.Flat, fcstd_path: str, scene_folder: str) -> None:
    """Write the flat's FreeCAD file and export it to the scene folder. Raises RuntimeError
    with the reason if either can't be done; the file and the folder's scene then stay as
    they were."""
    with _lock:
        doc = App.newDocument("Flat")
        tmp = fcstd_path + ".new.FCStd"
        try:
            doc.Label = _label(apartment["name"], "Flat")
            looks, labels = {}, {}  # labels: as typed, for the scene; the file's are what FreeCAD can hold
            groups = {g: doc.addObject("App::DocumentObjectGroup", g) for g in ("Floors", "Walls", "Windows", "Objects")}

            def add(group, name, label, shape, colour, transparency=0.0):
                obj = doc.addObject("Part::Feature", name)
                obj.Label, obj.Shape = _label(label, name), shape
                # The finish is said outright: the exporter would otherwise take it from words
                # in the label, and a label here is whatever a person typed.
                obj.addProperty("App::PropertyString", "RenderMaterial", "Render", "The surface's finish")
                obj.RenderMaterial = "glass" if transparency else "matte"
                groups[group].addObject(obj)
                looks[obj.Name], labels[obj.Name] = (colour, transparency), label
                return obj

            for room in layout.nodes(apartment, "room"):
                add("Floors", "Floor_" + room["id"].replace("-", "_"), f"Floor {room['name']}", floor_shape(room),
                    room["floor_colour"])
            for wall in layout.nodes(apartment, "wall"):
                shape, panes = wall_shapes(wall, layout.nodes(apartment, "opening", wall["id"]), apartment["ceiling_height"])
                name = "Wall_" + wall["id"].replace("-", "_")
                add("Walls", name, f"Wall {wall['id']}", shape, wall.get("colour", apartment["wall_colour"]))
                for n, pane in enumerate(panes):
                    add("Windows", f"{name}_glass{n + 1}", f"Glass {wall['id']} {n + 1}", pane, *GLASS)
            for o in layout.nodes(apartment, "object"):
                obj = add("Objects", "Obj_" + o["id"].replace("-", "_"), o["label"], object_shape(layout.placed(apartment, o)), o["colour"])
                obj.addProperty("App::PropertyString", "Kind", "Flat", "What this object is")
                obj.Kind = o["kind"]
            doc.recompute()
            doc.saveAs(tmp)
            App.closeDocument(doc.Name)  # the exporter opens the file itself
            doc = None
            _write_gui(tmp, looks, _camera(apartment))
            try:
                with contextlib.redirect_stdout(io.StringIO()):  # it lists every object
                    # FreeCAD names a document it opens after its file, so the name is given
                    freecad_export_cli.export_file(tmp, scene_folder, TOLERANCE, document=apartment["name"],
                                                   labels=labels)
            except SystemExit as e:
                raise RuntimeError(str(e))
            os.replace(tmp, fcstd_path)  # the file is never half written
        except RuntimeError:
            raise
        except Exception as e:  # FreeCAD's own errors, e.g. a shape it can't make
            raise RuntimeError(f"FreeCAD: {e}")
        finally:
            if doc is not None:
                App.closeDocument(doc.Name)
            if os.path.exists(tmp):
                os.remove(tmp)
