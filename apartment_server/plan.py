"""The flat's floor plan as a PNG, with a grid and every object's id, for a model to look at."""

import io

from PIL import Image, ImageDraw, ImageFont

from . import layout

SIZE = 1100  # pixels along the longer side of the plan
MARGIN = 60
INK = (40, 40, 40)


def _rgb(colour, lighten=0.0):
    return tuple(round(int(colour[i:i + 2], 16) * (1 - lighten) + 255 * lighten) for i in (1, 3, 5))


def plan_png(apartment: layout.Flat) -> bytes:
    rooms, walls = layout.nodes(apartment, "room"), layout.nodes(apartment, "wall")
    objects = [layout.placed(apartment, o) for o in layout.nodes(apartment, "object")]
    x1, y1, x2, y2 = layout.bounds(apartment)
    scale = SIZE / max(x2 - x1, y2 - y1)
    width, height = round((x2 - x1) * scale) + 2 * MARGIN, round((y2 - y1) * scale) + 2 * MARGIN
    px = lambda p: (MARGIN + (p[0] - x1) * scale, height - MARGIN - (p[1] - y1) * scale)  # north is up
    img = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(img)
    small, normal = ImageFont.load_default(13), ImageFont.load_default(15)

    for room in rooms:
        d.polygon([px(p) for p in room["outline"]], fill=_rgb(room["floor_colour"], 0.6))

    # a line every metre, numbered in millimetres along the left and bottom
    step = 1000
    x = (x1 // step) * step
    while x <= x2:
        if x >= x1:
            d.line([px((x, y1)), px((x, y2))], fill=(205, 205, 205))
            d.text((px((x, y1))[0], height - MARGIN + 22), f"{x:g}", fill=INK, font=small, anchor="mt")
        x += step
    y = (y1 // step) * step
    while y <= y2:
        if y >= y1:
            d.line([px((x1, y)), px((x2, y))], fill=(205, 205, 205))
            d.text((MARGIN - 22, px((x1, y))[1]), f"{y:g}", fill=INK, font=small, anchor="rm")
        y += step
    d.text((width - MARGIN, height - 14), "x (mm), east", fill=INK, font=small, anchor="rm")
    d.text((8, 14), "y (mm), north", fill=INK, font=small, anchor="lm")

    for obj in sorted(objects, key=lambda o: o["elevation"] + (0 if o["kind"] == "rug" else 1)):
        corners = [px(p) for p in layout.footprint(obj)]
        d.polygon(corners, fill=_rgb(obj["colour"], 0.25), outline=INK)
        d.line([corners[0], corners[1]], fill=INK, width=4)  # the thick side is the object's front

    for wall in walls:
        d.polygon([px(p) for p in layout.wall_footprint(wall)], fill=(70, 70, 70))
    for wall in walls:
        for o in layout.nodes(apartment, "opening", wall["id"]):
            gap = [px(p) for p in layout.wall_footprint(wall, o["offset"], o["offset"] + o["width"])]
            d.polygon(gap, fill=(150, 200, 235) if o["kind"] == "window" else "white", outline=(70, 70, 70))
            d.text(px(layout.opening_centre(apartment, o)), o["id"], fill=(20, 60, 140), font=small, anchor="mm",
                   stroke_width=3, stroke_fill="white")

    for room in rooms:
        xs, ys = [p[0] for p in room["outline"]], [p[1] for p in room["outline"]]
        d.text(px((min(xs) + 150, max(ys) - 150)), " ".join(room["name"].split()), fill=(110, 110, 110), font=normal, anchor="lt")
    for obj in objects:
        d.text(px(obj["position"]), obj["id"], fill=INK, font=small, anchor="mm", stroke_width=3, stroke_fill="white")

    out = io.BytesIO()
    img.save(out, "PNG", optimize=True)
    return out.getvalue()
