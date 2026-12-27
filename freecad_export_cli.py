# freecad_export_cli.py  -  standalone (no FreeCAD window) exporter for luxcore_render.py
#
#   pixi run python freecad_export_cli.py model.FCStd
#
# pixi provides FreeCAD's modules; without it, run this with FreeCAD's own Python.
# Writes <out>/scene.json (default out: out/scene in the repo) and binary PLY meshes in a
# meshes-* folder next to it (metres, global placement).
# Colors and the camera are read from the view data saved inside the .FCStd file,
# so set up the view in FreeCAD (perspective), save, then run this script.

import argparse, glob, json, math, os, random, re, shutil, struct, sys, tempfile, zipfile
import xml.etree.ElementTree as ET

DEFAULT_SCENE = os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "scene")


def _import_freecad():
    try:
        import FreeCAD  # noqa: F401
        return
    except ImportError:
        pass
    candidates = [
        os.path.join(sys.prefix, "lib"),  # conda / pixi environments with the freecad package
        "/Applications/FreeCAD.app/Contents/Resources/lib",
        "/Applications/FreeCAD.app/Contents/lib",
        "/usr/lib/freecad/lib",
        "/usr/lib/freecad-python3/lib",
    ] + glob.glob(os.path.expanduser("~/Applications/FreeCAD*.app/Contents/Resources/lib"))
    for c in candidates:
        if os.path.exists(os.path.join(c, "FreeCAD.so")) or os.path.exists(os.path.join(c, "FreeCAD.pyd")):
            sys.path.append(c)
            break
    try:
        import FreeCAD  # noqa: F401
    except ImportError as e:
        sys.exit(
            f"Cannot import FreeCAD ({e}).\n"
            f"This Python: {sys.executable} (version {sys.version.split()[0]})\n"
            "Run this script through pixi (pixi run python freecad_export_cli.py FILE.FCStd) or with\n"
            "FreeCAD's own Python, e.g.\n"
            "  /Applications/FreeCAD.app/Contents/Resources/bin/python freecad_export_cli.py FILE.FCStd"
        )


_import_freecad()
import FreeCAD as App  # noqa: E402
import Part  # noqa: E402,F401  (loads the Part module so shapes are available)
import gloss  # noqa: E402  (gloss units to the render's roughness, to check a Gloss value)

MIRROR_WORDS = ["peegli klaas", "mirror"]
GLASS_WORDS = ["klaas", "glass"]
LIGHT_VALUES = ["LuminousFlux", "Luminance"]  # an object with one of these is a light: it glows
# properties read only on a light: on any other object they would do nothing
LIGHT_ONLY = ["EmitTemperature", "GroundLuminance", "EmitGain", "BeamAngle", "EmitAngle", "Lamp",
              "ViewImage", "ViewLuminance"]
OWNED = ".written-by-freecad-export"  # marker file in each mesh folder this exporter wrote
MIN_KELVIN, MAX_KELVIN = 1667, 25000  # range of the colour temperature formula in luxcore_render.py
MIN_BEAM, MAX_BEAM = 5.0, 120.0  # BeamAngle range, degrees; 120 is a plain Lambertian surface
# Values of an object's optional RenderMaterial property. The last three are what the label and
# transparency otherwise decide: a model whose labels are free text (apartment_server) sets
# them, so that a sofa named "Glass" stays a sofa.
RENDER_MATERIALS = ["polished", "satin", "translucent", "glossy", "matte", "glass", "mirror"]
TEXTURE_FORMATS = [".jpg", ".jpeg", ".png"]  # image files a RenderTexture can be


# ------------------------------------------------------------ view data from the file
def _unpack_rgb(v):
    """FreeCAD packs colors as 0xRRGGBBAA."""
    return (((v >> 24) & 255) / 255, ((v >> 16) & 255) / 255, ((v >> 8) & 255) / 255)


def _read_material_list(data):
    """Decode a binary ShapeAppearance file (App::PropertyMaterialList, as FreeCAD 1.x saves it).

    Layout (little-endian): uint32 count, then per material:
    ambient, diffuse, specular, emissive (uint32 0xRRGGBBAA each),
    shininess (float), transparency (float). Version 3 appends strings we don't need.
    Returns the most common (diffuse_rgb, transparency), or None.
    """
    (count,) = struct.unpack_from("<I", data, 0)
    off = 4
    if count == 0 or count > 10_000_000 or len(data) < off + count * 24:
        return None
    seen = {}
    for _ in range(count):
        _amb, diff, _spec, _emis = struct.unpack_from("<4I", data, off)
        _shin, transp = struct.unpack_from("<2f", data, off + 16)
        off += 24
        key = (_unpack_rgb(diff), round(transp, 3))
        seen[key] = seen.get(key, 0) + 1
    return max(seen, key=seen.get)  # per-face colors: take the most common one


def read_gui_data(path):
    """Return ({object_name: {"color": (r,g,b), "transparency": t}}, camera_text)
    from GuiDocument.xml and the ShapeAppearance files inside the FCStd."""
    looks, camera, old = {}, None, set()
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        if "GuiDocument.xml" not in names:
            return looks, camera
        root = ET.fromstring(z.read("GuiDocument.xml"))
        for vp in root.iter("ViewProvider"):
            name = vp.get("name")
            for prop in vp.iter("Property"):
                pname = prop.get("name")
                if pname == "ShapeAppearance":  # FreeCAD 1.x
                    ml = prop.find("MaterialList")
                    fname = ml.get("file") if ml is not None else None
                    if fname and fname in names:
                        if not ml.get("version"):  # saved by FreeCAD before 1.0
                            old.add(name)
                        elif res := _read_material_list(z.read(fname)):
                            looks[name] = {"color": res[0], "transparency": res[1]}
                elif pname == "ShapeColor":  # saved by FreeCAD before 1.0
                    old.add(name)
        cam = root.find(".//Camera")
        if cam is not None:
            camera = cam.get("settings")
    if old - set(looks):
        n = len(old - set(looks))
        print(f"Warning: {n} object{'s have' if n != 1 else ' has'} colours in a format from before FreeCAD 1.0, "
              "which this exporter doesn't read; they render grey. Open and save the file in FreeCAD 1.x.")
    return looks, camera


def parse_camera(text):
    """Turn the Open Inventor camera text into origin/target/up/fov (metres, degrees).

    An orthographic view has no usable position or angle for a perspective render, so it
    is refused.
    """
    if not text:
        return None
    num = r"(-?[\d.eE+-]+)"
    pos = re.search(r"position\s+" + r"\s+".join([num] * 3), text)
    ori = re.search(r"orientation\s+" + r"\s+".join([num] * 4), text)
    if not (pos and ori):
        return None
    origin = App.Vector(*map(float, pos.groups()))
    ax, ay, az, angle = map(float, ori.groups())
    rot = App.Rotation(App.Vector(ax, ay, az), math.degrees(angle))
    direction = rot.multVec(App.Vector(0, 0, -1))
    up = rot.multVec(App.Vector(0, 1, 0))
    ha = re.search(r"heightAngle\s+" + num, text)
    if "PerspectiveCamera" in text and ha:
        fov = math.degrees(float(ha.group(1)))
    else:
        sys.exit(
            "The view saved in the file is orthographic, which can't be rendered as seen in FreeCAD.\n"
            "In FreeCAD switch to perspective (View > Perspective view, or V then P), set up the\n"
            "view and save the file. Note that every save stores the current view."
        )
    target = origin + direction * 1000.0
    m = lambda v: [v.x * 0.001, v.y * 0.001, v.z * 0.001]
    # fov is FreeCAD's heightAngle: it spans the shorter side of the view.
    # luxcore_render.py converts it for the image size it renders.
    return {"origin": m(origin), "target": m(target), "up": [up.x, up.y, up.z], "fov": fov}


# ------------------------------------------------------------ objects
def visible(obj):
    if not getattr(obj, "Visibility", False):
        return False
    for parent in obj.InListRecursive:
        if parent.isDerivedFrom("App::Part") or parent.isDerivedFrom("App::DocumentObjectGroup"):
            if not getattr(parent, "Visibility", True):
                return False
    return True


def renderable(obj):
    if not obj.isDerivedFrom("Part::Feature"):
        return False
    parent = obj.getParentGeoFeatureGroup()
    if parent is not None and parent.isDerivedFrom("PartDesign::Body"):
        return False
    return not obj.Shape.isNull() and bool(obj.Shape.Faces)


def has_word(label, words):
    return any(re.search(r"\b" + re.escape(w.lower()) + r"\b", label.lower()) for w in words)


def render_material(obj):
    """The object's optional RenderMaterial: a finish that the label and colour can't tell."""
    return str(getattr(obj, "RenderMaterial", "")).strip().lower()


def material_type(label, render_material="", transparency=0.0):
    """The surface finish, from the RenderMaterial, else the label, else how see-through the
    object is in FreeCAD. Whether the object also glows is separate: see is_light."""
    if render_material:
        return render_material
    if has_word(label, MIRROR_WORDS):
        return "mirror"
    if has_word(label, GLASS_WORDS) or transparency > 0.3:  # see-through in FreeCAD: glass
        return "glass"
    return "matte"


def is_light(obj):
    """Whether the object glows in the render: it has a light value (LuminousFlux or
    Luminance). Its label doesn't matter."""
    return any(hasattr(obj, name) for name in LIGHT_VALUES)


def stray_light_properties(obj):
    """The light properties of an object that is no light (it has no light value): they would
    do nothing, and the object would render as a plain surface."""
    return [] if is_light(obj) else [name for name in LIGHT_ONLY if hasattr(obj, name)]


def _float_property(obj, name):
    """The object's property as a float, None if it has none, nan if it's not a number."""
    if not hasattr(obj, name):
        return None
    try:
        return float(getattr(obj, name))
    except (TypeError, ValueError):
        return math.nan


def light_settings(obj):
    """Read the settings of a light object (see is_light). Returns (settings for scene.json, temperature problems,
    brightness problems, other problems); each problem is a line naming the object."""
    label, s = obj.Label, {}
    temp, bright, other = [], [], []

    # required: the colour temperature of the real light source, e.g. as printed on the
    # bulb. No default, so a guessed light colour can't slip into a render.
    kelvin = _float_property(obj, "EmitTemperature")
    if kelvin is None:
        temp.append(f"{label}: no EmitTemperature")
    elif not MIN_KELVIN <= kelvin <= MAX_KELVIN:  # also false for nan
        temp.append(f"{label}: EmitTemperature {kelvin:g} is outside {MIN_KELVIN}-{MAX_KELVIN} K")
    else:
        s["emit_temperature"] = kelvin

    # exactly one: how much light the real source gives. Lamps give their flux, openings
    # such as daylight panels their luminance. A light has at least one (is_light).
    flux, lum = _float_property(obj, "LuminousFlux"), _float_property(obj, "Luminance")
    if flux is not None and lum is not None:
        bright.append(f"{label}: both LuminousFlux and Luminance; give one")
    else:
        name, value = ("LuminousFlux", flux) if flux is not None else ("Luminance", lum)
        if not (math.isfinite(value) and value > 0):
            bright.append(f"{label}: {name} {value:g} must be a number above 0")
        s["luminous_flux" if flux is not None else "luminance"] = value

    # optional, on an opening: the luminance of the ground and what stands on it, seen looking
    # down through the opening; Luminance is then the sky's, seen looking up
    ground = _float_property(obj, "GroundLuminance")
    if ground is not None:
        if lum is None:
            other.append(f"{label}: GroundLuminance without Luminance (the sky's); only an opening has both")
        elif not (math.isfinite(ground) and ground >= 0):
            other.append(f"{label}: GroundLuminance {ground:g} must be a number, 0 or more")
        else:
            s["ground_luminance"] = ground

    # optional: the part's brightness relative to the other parts of its lamp
    gain = _float_property(obj, "EmitGain")
    s["emit_gain"] = 1.0 if gain is None else gain
    if not (math.isfinite(s["emit_gain"]) and s["emit_gain"] > 0):
        other.append(f"{label}: EmitGain {s['emit_gain']:g} must be a number above 0")
    # EmitAngle (a light cone with a hard edge) is gone: 90, all directions, is what an object
    # without it gives; any other value would silently render as that
    angle = _float_property(obj, "EmitAngle")
    if angle is not None and angle != 90:
        other.append(f"{label}: EmitAngle {angle:g} is no longer used; give the lamp's BeamAngle instead")

    # optional, on a lamp such as a spotlight: its beam angle as a datasheet gives it, the full
    # angle at which the light falls to half of the beam's middle; the light then fades
    # smoothly outwards (see beam_exponent in the render). Without it: all directions.
    beam = _float_property(obj, "BeamAngle")
    if beam is not None:
        if flux is None:
            other.append(f"{label}: BeamAngle without LuminousFlux; only a lamp has a beam")
        elif not (math.isfinite(beam) and MIN_BEAM <= beam <= MAX_BEAM):
            other.append(f"{label}: BeamAngle {beam:g} must be {MIN_BEAM:g} to {MAX_BEAM:g} degrees")
        else:
            s["beam_angle"] = beam

    # optional: the name of the lamp this object is a part of; the parts of one lamp share
    # its LuminousFlux
    if hasattr(obj, "Lamp"):
        lamp = str(obj.Lamp).strip()
        if not lamp:
            other.append(f"{label}: Lamp is empty; name the lamp or remove the property")
        elif lum is not None:
            other.append(f"{label}: Lamp '{lamp}' with Luminance; only a LuminousFlux is shared by a lamp's parts")
        else:
            s["lamp"] = lamp
    return s, temp, bright, other


def translucent_settings(obj):
    """Read a translucent object's settings (e.g. a frosted lamp shade). Returns (settings for
    scene.json, problems). Transmission and Reflection are the shares of the light falling on
    it that it lets through (spread in all directions) and that it reflects."""
    s, problems = {}, []
    for name, key in (("Transmission", "transmission"), ("Reflection", "reflection")):
        value = _float_property(obj, name)
        if value is None:
            problems.append(f"{obj.Label}: RenderMaterial translucent needs a float property {name} (0 to 1)")
        elif not 0 <= value <= 1:  # also false for nan
            problems.append(f"{obj.Label}: {name} {value:g} must be 0 to 1")
        else:
            s[key] = value
    if len(s) == 2 and s["transmission"] + s["reflection"] > 1:
        problems.append(f"{obj.Label}: Transmission + Reflection is {s['transmission'] + s['reflection']:g}; "
                        "it can't give off more light than falls on it (at most 1)")
    return s, problems


def glossy_settings(obj, color):
    """Read a glossy (coated) object's settings, e.g. melamine or lacquered wood. Returns
    (settings for scene.json, problems). Gloss: how glossy its coat is, in gloss units at 60
    degrees (ISO 2813), as a datasheet or a gloss meter gives it. color: its FreeCAD colour."""
    value = _float_property(obj, "Gloss")
    if value is None:
        return {}, [f"{obj.Label}: RenderMaterial glossy needs a float property Gloss (gloss units at "
                    "60 degrees, from the datasheet or a gloss meter)"]
    try:  # a value no coat over this colour can give fails here rather than in the render
        gloss.roughness(value, gloss.luminance(_linear(color)))
    except ValueError as e:
        return {}, [f"{obj.Label}: {e}"]
    return {"gloss": value}, []


def _linear(c):
    """sRGB screen colour to linear light, as luxcore_render.linear does."""
    return [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in c]


def texture_settings(obj, doc_dir, kind):
    """Read an object's optional texture: RenderTexture, an image (a path relative to the
    .FCStd's folder, or absolute), and TextureSize, the metres its side covers. Returns
    ({"path", "size"} or None, problems). kind: the object's finish; only a matte or glossy
    surface takes a texture, whose average colour the render sets to the FreeCAD colour.
    With the optional TextureProjection (two of x, y, z; see projected_uvs) the settings also
    have "projection": the two axes (0, 1 or 2) and the metres the image covers along each,
    its longer side covering TextureSize. With the optional RenderHeightMap (a .png of heights,
    laid on as the texture is) and HeightRange (mm between its black and its white) they have
    "height_map" (its path) and "height_range" (mm)."""
    image, size = getattr(obj, "RenderTexture", None), _float_property(obj, "TextureSize")
    if image is None:
        return None, ([f"{obj.Label}: TextureSize without RenderTexture"] if size is not None else []) + [
            f"{obj.Label}: {name} without RenderTexture (the relief is laid on as the texture is)"
            for name in ("RenderHeightMap", "HeightRange") if getattr(obj, name, None) is not None]
    problems = []
    image = str(image).strip()
    path = os.path.join(doc_dir, os.path.expanduser(image))  # an absolute path stays as it is
    if not image:
        problems.append(f"{obj.Label}: RenderTexture is empty; name an image or remove the property")
    elif not os.path.isfile(path):
        problems.append(f"{obj.Label}: RenderTexture '{image}': no such file ({path})")
    elif os.path.splitext(path)[1].lower() not in TEXTURE_FORMATS:
        problems.append(f"{obj.Label}: RenderTexture '{image}' must be one of " + ", ".join(TEXTURE_FORMATS))
    elif error := image_error(path):
        problems.append(f"{obj.Label}: RenderTexture '{image}' isn't a readable image ({error})")
    if size is None:
        problems.append(f"{obj.Label}: RenderTexture needs a float property TextureSize "
                        "(metres the image's side covers)")
    elif not (math.isfinite(size) and size > 0):
        problems.append(f"{obj.Label}: TextureSize {size:g} must be a number above 0")
    if kind not in ("matte", "glossy"):
        problems.append(f"{obj.Label}: RenderTexture on a {kind} surface; only a matte or glossy one takes a texture")
    settings = {"path": path, "size": size}
    axes = str(getattr(obj, "TextureProjection", "")).strip().lower()
    if axes and (len(axes) != 2 or axes[0] == axes[1] or any(a not in "xyz" for a in axes)):
        problems.append(f"{obj.Label}: TextureProjection '{axes}' must be two different axes of x, y, z, "
                        "e.g. 'xy'; remove the property for the default layout")
    elif axes and not problems:
        from PIL import Image  # see image_error

        with Image.open(path) as im:
            width, height = im.size
        metre = size / max(width, height)  # metres per pixel
        settings["projection"] = ("xyz".index(axes[0]), "xyz".index(axes[1]), width * metre, height * metre)
    # optional relief on the textured surface: an image of heights, laid on as the texture is
    relief, span = getattr(obj, "RenderHeightMap", None), _float_property(obj, "HeightRange")
    if relief is None:
        if span is not None:
            problems.append(f"{obj.Label}: HeightRange without RenderHeightMap")
    else:
        relief = str(relief).strip()
        rpath = os.path.join(doc_dir, os.path.expanduser(relief))
        if not relief:
            problems.append(f"{obj.Label}: RenderHeightMap is empty; name an image or remove the property")
        elif not os.path.isfile(rpath):
            problems.append(f"{obj.Label}: RenderHeightMap '{relief}': no such file ({rpath})")
        elif os.path.splitext(rpath)[1].lower() != ".png":
            problems.append(f"{obj.Label}: RenderHeightMap '{relief}' must be a .png (a JPEG's blocks would show as relief)")
        elif error := image_error(rpath):
            problems.append(f"{obj.Label}: RenderHeightMap '{relief}' isn't a readable image ({error})")
        if span is None:
            problems.append(f"{obj.Label}: RenderHeightMap needs a float property HeightRange "
                            "(mm of height between the image's black and its white)")
        elif not (math.isfinite(span) and span > 0):
            problems.append(f"{obj.Label}: HeightRange {span:g} must be a number above 0")
        settings["height_map"], settings["height_range"] = rpath, span
    return settings, problems


def view_settings(obj, doc_dir):
    """Read an opening's optional picture of the view outside: ViewImage, an image (a path
    relative to the .FCStd's folder, or absolute), and ViewLuminance, the luminance (cd/m²) of
    the image's white. Returns ({path, luminance} or None, problems). Only an opening with
    GroundLuminance takes one: its light comes from the sky and the ground as before, and the
    camera sees the picture."""
    image, lum = getattr(obj, "ViewImage", None), _float_property(obj, "ViewLuminance")
    if image is None:
        return None, [f"{obj.Label}: ViewLuminance without ViewImage"] if lum is not None else []
    problems = []
    image = str(image).strip()
    path = os.path.join(doc_dir, os.path.expanduser(image))  # an absolute path stays as it is
    if not image:
        problems.append(f"{obj.Label}: ViewImage is empty; name an image or remove the property")
    elif not os.path.isfile(path):
        problems.append(f"{obj.Label}: ViewImage '{image}': no such file ({path})")
    elif os.path.splitext(path)[1].lower() not in TEXTURE_FORMATS:
        problems.append(f"{obj.Label}: ViewImage '{image}' must be one of " + ", ".join(TEXTURE_FORMATS))
    elif error := image_error(path):
        problems.append(f"{obj.Label}: ViewImage '{image}' isn't a readable image ({error})")
    if lum is None:
        problems.append(f"{obj.Label}: ViewImage needs a float property ViewLuminance "
                        "(cd/m2 of the image's white); find it out, don't guess it")
    elif not (math.isfinite(lum) and lum > 0):
        problems.append(f"{obj.Label}: ViewLuminance {lum:g} must be a number above 0")
    if _float_property(obj, "GroundLuminance") is None:
        problems.append(f"{obj.Label}: ViewImage without GroundLuminance; only an opening with the sky "
                        "above and the ground below takes a picture of the view")
    return (None if problems else {"path": path, "luminance": lum}), problems


def image_error(path):
    """Why the image can't be read, or None. The whole image is decoded: an empty, cut-off or
    renamed file would otherwise pass the export and only fail the render."""
    from PIL import Image  # in the pixi environment; FreeCAD's own Python may not have it
    try:
        with Image.open(path) as im:
            im.load()
    except Exception as e:  # Pillow raises several kinds (OSError, SyntaxError, ValueError, ...)
        return str(e) or type(e).__name__
    return None


AXIS_TOLERANCE = 1.0  # degrees a textured piece's longest straight edge may be off x, y or z


def piece_direction_problem(piece):
    """Why the image can't be laid on this piece, or None. piece_uvs lays it along x, y or z,
    so a board turned to another angle (e.g. 45 degrees in the floor) would get its grain
    across at an angle and the wrong scale. Checks the piece's longest straight edge; a piece
    without straight edges isn't checked."""
    lines = [e for e in piece.Edges if e.Curve.TypeId == "Part::GeomLine" and e.Length > 0]
    if not lines:
        return None
    edge = max(lines, key=lambda e: e.Length)
    d = edge.Vertexes[-1].Point - edge.Vertexes[0].Point
    off = math.degrees(math.acos(min(1.0, max(abs(d.x), abs(d.y), abs(d.z)) / d.Length)))
    if off > AXIS_TOLERANCE:
        return (f"its longest edge is {off:.1f} degrees off the x, y and z axes; a texture is laid "
                "only along them (turn the piece to 0 or 90 degrees)")
    return None


def piece_uvs(points, size, seed):
    """Texture coordinates (s, t) of one piece's mesh points (mm), e.g. of one floor board.

    The image is laid flat on the piece's two longest sides (of x, y, z), its up-and-down
    direction along the longest, so that wood grain runs along a board. size: the metres the
    image's side covers. Each piece starts at its own random place in the image (seed), so
    neighbouring boards don't continue each other's grain.
    """
    extent = [max(p[a] for p in points) - min(p[a] for p in points) for a in range(3)]
    along, across = sorted(range(3), key=lambda a: -extent[a])[:2]
    rnd = random.Random(seed)
    ds, dt = rnd.random(), rnd.random()
    return [(p[across] * 0.001 / size + ds, p[along] * 0.001 / size + dt) for p in points]


def projected_uvs(points, projection):
    """Texture coordinates (s, t) of one piece's mesh points (mm) for a TextureProjection,
    e.g. of one wall tile or a stone worktop: the image is laid once, at its own proportions,
    from the piece's corner, where piece_uvs starts at a random place.

    projection: (the axis s runs along, the axis t runs along, the metres the image covers
    along s, and along t), axes as 0, 1, 2 for x, y, z. The image's left column and top row
    (t = 0) lie at the piece's lowest values on the two axes, so seen against the third axis
    the image is mirrored for some pairs of axes; a piece larger than the image repeats it.
    """
    axis_s, axis_t, width, height = projection
    start_s, start_t = (min(p[a] for p in points) for a in (axis_s, axis_t))
    return [((p[axis_s] - start_s) * 0.001 / width, (p[axis_t] - start_t) * 0.001 / height) for p in points]


def tessellate_textured(shape, tolerance, size, name, label, projection=None):
    """Tessellate a textured shape solid by solid (each board of a floor is one), with each
    piece's texture coordinates. Returns (points, faces, uvs) as one mesh, and problems: one
    line naming the object for each piece the image can't be laid on. With a projection (see
    projected_uvs) the object names the image's directions itself, so the pieces' own
    directions aren't checked."""
    points, faces, uvs, problems = [], [], [], []
    pieces = shape.Solids or [shape]
    for k, piece in enumerate(pieces):
        if not projection and (problem := piece_direction_problem(piece)):
            where = f"solid {k + 1} of {len(pieces)}" if shape.Solids else "its shape"
            problems.append(f"{label}: {where}: {problem}")
        p, f = piece.tessellate(tolerance)
        base = len(points)
        points += p
        faces += [(a + base, b + base, c + base) for a, b, c in f]
        xyz = [(v.x, v.y, v.z) for v in p]
        if xyz:
            uvs += projected_uvs(xyz, projection) if projection else piece_uvs(xyz, size, f"{name}:{k}")
    return points, faces, uvs, problems


def lamp_problems(lights, left_out):
    """Problems with lamps of several parts. lights: (label, settings) of the exported light
    objects; left_out: (label, lamp, reason) of the parts of named lamps that aren't exported.
    A lamp with only some of its parts exported would give the missing parts' light to the
    rest, so that fails; a lamp left out entirely is fine."""
    problems, flux = [], {}
    for label, s in lights:
        if "lamp" in s and "luminous_flux" in s:
            flux.setdefault(s["lamp"], []).append((label, s["luminous_flux"]))
    for lamp, parts in flux.items():
        values = {v for _, v in parts}
        if len(values) > 1 and max(values) - min(values) > 1e-6 * max(values):
            problems.append(f"lamp '{lamp}': its parts give different LuminousFlux ("
                            + ", ".join(f"{label} {v:g}" for label, v in parts) + "); give each the lamp's flux")
    for label, lamp, reason in left_out:
        if lamp in flux:
            problems.append(f"lamp '{lamp}': part {label} is {reason}, the other parts are exported; "
                            "show it, or leave out the whole lamp")
    return problems


def mesh_area(points, faces):
    """Surface area in m² of a mesh in mm, as written to its PLY file."""
    total = 0.0
    for a, b, c in faces:
        u, v = points[b] - points[a], points[c] - points[a]
        total += u.cross(v).Length / 2
    return total * 1e-6


def write_ply(path, points, faces, uvs=None):
    """Binary PLY in metres. uvs: texture coordinates per point, written as s and t: LuxCore
    ignores the more common u and v."""
    with open(path, "wb") as f:
        f.write(
            (
                "ply\nformat binary_little_endian 1.0\n"
                f"element vertex {len(points)}\n"
                "property float x\nproperty float y\nproperty float z\n"
                + ("property float s\nproperty float t\n" if uvs else "")
                + f"element face {len(faces)}\n"
                "property list uchar int vertex_indices\nend_header\n"
            ).encode("ascii")
        )
        for i, p in enumerate(points):
            f.write(struct.pack("<3f", p.x * 0.001, p.y * 0.001, p.z * 0.001))
            if uvs:
                f.write(struct.pack("<2f", *uvs[i]))
        for a, b, c in faces:
            f.write(struct.pack("<B3i", 3, a, b, c))


def main():
    ap = argparse.ArgumentParser(description="Export a FreeCAD file for luxcore_render.py")
    ap.add_argument("file", help=".FCStd file")
    ap.add_argument("--out", default=DEFAULT_SCENE, help="output folder (default: out/scene)")
    ap.add_argument("--tolerance", type=float, default=0.5, help="tessellation accuracy in mm (default: %(default)s)")
    ap.add_argument("--skip", nargs="*", default=[], help="skip objects whose label contains these words")
    args = ap.parse_args()
    count = export_file(args.file, args.out, args.tolerance, args.skip)
    print(f"Exported {count} objects to {os.path.abspath(os.path.expanduser(args.out))}")


def export_file(file, out, tolerance=0.5, skip=(), document=None, labels=None):
    """Export the .FCStd `file` to the scene folder `out`, as the command does. Returns the
    number of objects; exits (SystemExit with the reason) if the model can't be exported,
    and the folder's previous scene then stays as it was. `document` is the name to give the
    scene instead of the FreeCAD document's label, and `labels` ({object name: label}) the
    labels to give its objects instead of FreeCAD's, which can't hold every text and are
    made unique."""
    args = argparse.Namespace(tolerance=tolerance, skip=list(skip), document=document, labels=labels or {})
    path = os.path.abspath(os.path.expanduser(file))
    out = os.path.abspath(os.path.expanduser(out))
    os.makedirs(out, exist_ok=True)
    # The meshes go into a new folder inside out/, and scene.json, which names them, is
    # swapped in last with one atomic rename. Until then the previous scene stays usable;
    # a failed export only leaves its unfinished folder, which is removed.
    previous = mesh_dirs(out)
    stage = tempfile.mkdtemp(prefix="meshes-", dir=out)
    open(os.path.join(stage, OWNED), "w").close()  # marks the folder as ours to delete later
    try:
        count = export(path, out, stage, args)
    except BaseException:
        shutil.rmtree(stage, ignore_errors=True)
        raise
    # the new scene is live; remove what only the previous one used. A failure here must not
    # undo the publish, so it's only reported.
    try:
        for old in previous:  # found before the new folder was made, so it's not among them
            shutil.rmtree(os.path.join(out, old))
    except OSError as e:
        print(f"Warning: could not remove the previous export's meshes: {e}")
    return count


def mesh_dirs(out):
    """Mesh folders, written by this exporter, that out/scene.json refers to."""
    try:
        with open(os.path.join(out, "scene.json"), encoding="utf-8") as f:
            plys = [o.get("ply") for o in json.load(f)["objects"]]
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return set()
    dirs = {p.split("/")[0] for p in plys if isinstance(p, str) and "/" in p}
    return {d for d in dirs if os.path.isfile(os.path.join(out, d, OWNED))}


def export(path, out, stage, args):
    looks, camera_text = read_gui_data(path)
    print(f"Read colors for {len(looks)} view objects")
    camera = parse_camera(camera_text)
    if camera is None:
        sys.exit("No saved camera found in the file. Open it in FreeCAD, set the view, save, and retry.")

    doc = App.openDocument(path)
    try:
        return export_document(doc, looks, camera, path, out, stage, args)
    finally:  # also when it fails: FreeCAD would hand a document left open to the next export
        App.closeDocument(doc.Name)


def export_document(doc, looks, camera, path, out, stage, args):
    doc.recompute()

    objects, bad_materials = [], []
    bad_temp, bad_bright, bad_other, lights, left_out = [], [], [], [], []
    bad_stray = []  # objects with light properties but no light value
    bad_textures, images = [], {}  # images: texture file -> its name in the mesh folder

    # a part of a named lamp that isn't exported. Its Lamp alone tells: a part left without
    # its light value must not give its light to the rest either.
    def leave_out(obj, reason):
        if str(getattr(obj, "Lamp", "")).strip():
            left_out.append((obj.Label, str(obj.Lamp).strip(), reason))

    for obj in doc.Objects:
        if not renderable(obj):
            if obj.isDerivedFrom("Part::Feature") and (obj.Shape.isNull() or not obj.Shape.Faces):
                leave_out(obj, "without a shape")
            continue
        if not visible(obj):
            leave_out(obj, "hidden")
            continue
        if any(w.lower() in obj.Label.lower() for w in args.skip):
            leave_out(obj, "skipped (--skip)")
            continue
        # optional finish that the label and colour can't tell, e.g. "polished" for a chrome
        # door handle
        finish = render_material(obj)
        if finish and finish not in RENDER_MATERIALS:
            bad_materials.append(f"{obj.Label}: RenderMaterial '{finish}'")
        finish_settings = {}  # the finish's own settings for scene.json
        if finish == "translucent":
            finish_settings, problems_ = translucent_settings(obj)
            bad_other += problems_
        kind = material_type(obj.Label, finish, looks.get(obj.Name, {}).get("transparency", 0.0))
        color = list(looks.get(obj.Name, {}).get("color", (0.8, 0.8, 0.8)))
        if finish == "glossy":
            glossy, problems_ = glossy_settings(obj, color)
            finish_settings.update(glossy)
            bad_other += problems_
        # optional image on the surface, e.g. wood grain on floor boards
        texture, problems_ = texture_settings(obj, os.path.dirname(path), kind)
        bad_textures += problems_
        shape = obj.Shape.copy()
        shape.Placement = obj.getGlobalPlacement()
        if texture and not problems_:
            points, faces, uvs, problems_ = tessellate_textured(shape, args.tolerance, texture["size"],
                                                               obj.Name, obj.Label, texture.get("projection"))
            bad_textures += problems_
        else:
            (points, faces), uvs = shape.tessellate(args.tolerance), None
        if not faces:
            leave_out(obj, "without faces after tessellation")
            continue
        fname = f"mesh_{len(objects):03d}.ply"
        write_ply(os.path.join(stage, fname), points, faces, uvs)
        fname = f"{os.path.basename(stage)}/{fname}"  # path relative to out/
        objects.append(
            {
                "label": args.labels.get(obj.Name, obj.Label),
                "ply": fname,
                "color": color,
                "material": kind,
                **finish_settings,
            }
        )
        if uvs:  # the image goes into the mesh folder, once however many objects use it
            if texture["path"] not in images:
                images[texture["path"]] = f"texture_{len(images):02d}{os.path.splitext(texture['path'])[1].lower()}"
                shutil.copyfile(texture["path"], os.path.join(stage, images[texture["path"]]))
            objects[-1]["texture"] = f"{os.path.basename(stage)}/{images[texture['path']]}"
            if "height_map" in texture:  # the surface's relief, laid on by the same texture coordinates
                relief = texture["height_map"]
                if relief not in images:
                    images[relief] = f"texture_{len(images):02d}.png"
                    shutil.copyfile(relief, os.path.join(stage, images[relief]))
                objects[-1]["height_map"] = f"{os.path.basename(stage)}/{images[relief]}"
                objects[-1]["height_range"] = texture["height_range"]
        if is_light(obj):  # glows, whatever its finish
            settings, temp, bright, other = light_settings(obj)
            settings["area"] = mesh_area(points, faces)  # the glowing surface, in m²
            if not settings["area"] > 0:
                other.append(f"{obj.Label}: its mesh has no area")
            objects[-1].update(settings)
            lights.append((obj.Label, settings))
            view, problems_ = view_settings(obj, os.path.dirname(path))  # what the camera sees in an opening
            other += problems_
            if view:
                if view["path"] not in images:
                    images[view["path"]] = f"texture_{len(images):02d}{os.path.splitext(view['path'])[1].lower()}"
                    shutil.copyfile(view["path"], os.path.join(stage, images[view["path"]]))
                objects[-1]["view_image"] = f"{os.path.basename(stage)}/{images[view['path']]}"
                objects[-1]["view_luminance"] = view["luminance"]
            bad_temp += temp
            bad_bright += bright
            bad_other += other
        stray = stray_light_properties(obj)
        if stray:
            bad_stray.append(f"{obj.Label}: {', '.join(stray)}")
        light = ", light" if is_light(obj) else ""
        textured = ", texture" if "texture" in objects[-1] else ""
        print(f"  {obj.Label} -> {fname} ({objects[-1]['material']}{light}{textured})")

    problems = []  # report every kind of problem at once, so one edit round fixes them all
    if bad_temp:
        problems.append(
            "Every light source needs the colour temperature of the real light, in kelvin:\n  "
            + "\n  ".join(bad_temp)
            + "\nFind it out (e.g. on the bulb or its box: 3000K, or a code like 830 = 3000 K) and "
            "add a float property EmitTemperature to each of these objects. Don't guess it."
        )
    if bad_stray:
        problems.append(
            "Light properties on objects that are no lights (an object is a light only with a "
            "LuminousFlux or a Luminance):\n  "
            + "\n  ".join(bad_stray)
            + "\nIf the object is a light, add a float property with the amount of light of its real "
            "source: LuminousFlux (lm) for a lamp or Luminance (cd/m2) for an opening such as a daylight "
            "panel; find the value out, don't guess it. If it is no light, remove these properties."
        )
    if bad_bright:
        problems.append(
            "Every light source needs one amount of light, that of the real source:\n  "
            + "\n  ".join(bad_bright)
            + "\nGive each of these objects one float property above 0: LuminousFlux (lm) for a lamp, the light "
            "leaving its glowing surfaces (a datasheet's luminaire flux is close enough when the housing "
            "in the model blocks little of it), or Luminance (cd/m2) for an opening such as a daylight "
            "panel. Find the value out (datasheet, bulb box, measurement, or ask); don't guess it."
        )
    bad_other += lamp_problems(lights, left_out)
    if bad_other:
        problems.append("Invalid light or material settings:\n  " + "\n  ".join(bad_other))
    if bad_materials:
        problems.append("Unknown RenderMaterial (known: " + ", ".join(RENDER_MATERIALS) + "):\n  "
                        + "\n  ".join(bad_materials))
    if bad_textures:
        problems.append("Invalid texture settings:\n  " + "\n  ".join(bad_textures))
    if problems:
        sys.exit("\n\n".join(problems))
    if not objects:
        sys.exit("Nothing visible to export")
    scene = {
        "document": doc.Label if args.document is None else args.document,
        "camera": camera,
        "objects": objects,
    }
    manifest = os.path.join(stage, "scene.json.new")
    with open(manifest, "w", encoding="utf-8") as f:
        json.dump(scene, f, ensure_ascii=False, indent=2)
    os.replace(manifest, os.path.join(out, "scene.json"))  # publish: the new scene is live
    return len(objects)


if __name__ == "__main__":
    main()
