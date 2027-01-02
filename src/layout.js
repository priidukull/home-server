/* A flat as plain data: one tree of nodes. Here is only what the scene needs of it: reading
the tree and placing its objects.

A node's `id` is unique among all nodes, whatever their type; an opening and an attached
object have a `parent`, another node's id:

    wall
      opening   in a wall: a door, a window or a gap
    room        a floor and a name
    object      on the floor
      object    attached to another object (a lamp on a table)
      recess    a box-shaped hole in an object (a sink's, in a worktop)

A node with a parent is placed in its parent's frame, so it moves with its parent.

The coordinates and what each value means are written out in docs/flat-format.md. The
names of the values are the flat's JSON's (`built_in`, `floor_colour`), not JavaScript's.
*/

// kind: {"built_in": a feature of the flat unless said otherwise, "parts": its shape (without
// them it is a plain box)}. A kind has no size or colour of its own, and neither has a wall
// or a floor: each is given with the thing, so no flat gets guessed values.
import catalogue from "../apartment_server/catalogue.json" with { type: "json" };

const CATALOGUE = new Map(Object.entries(catalogue)); // a Map, so that no kind is found that the file doesn't have ("constructor")

const WHOLE = [{ shape: "box", from: [0, 0, 0], to: [1, 1, 1] }]; // the shape of a kind without parts

/** What is wrong with a flat or an edit, in words for whoever asked. */
export class LayoutError extends Error {
  name = "LayoutError";
}

// ------------------------------------------------------------------ small geometry
/** The point turned counterclockwise about the origin. */
function turn(x, y, degrees) {
  const c = Math.cos(degrees * (Math.PI / 180)), s = Math.sin(degrees * (Math.PI / 180));
  return [x * c - y * s, x * s + y * c];
}

/** `a` modulo `b` for b > 0, never below zero (JavaScript's % takes the sign of `a`). */
function modulo(a, b) {
  const r = a % b;
  return r < 0 ? r + b : r === 0 ? 0 : r; // also no -0
}

/** The four corners of an object's footprint on the plan, counterclockwise. */
function footprint(obj) {
  const [cx, cy] = obj.position, [w, d] = obj.size;
  return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]].map(([px, py]) => {
    const [x, y] = turn(px, py, obj.rotation);
    return [cx + x, cy + y];
  });
}

/** The rectangle a wall covers. It reaches half its thickness past each end, as it is built,
to fill corners. */
function wallFootprint(wall) {
  const [x1, y1] = wall.from, [x2, y2] = wall.to;
  const length = Math.hypot(x2 - x1, y2 - y1);
  const ux = (x2 - x1) / length, uy = (y2 - y1) / length;
  const nx = -uy, ny = ux, t = wall.thickness / 2;
  const a = -t, b = length + t;
  return [[x1 + ux * a - nx * t, y1 + uy * a - ny * t], [x1 + ux * b - nx * t, y1 + uy * b - ny * t],
          [x1 + ux * b + nx * t, y1 + uy * b + ny * t], [x1 + ux * a + nx * t, y1 + uy * a + ny * t]];
}

export function wallLength(wall) {
  return Math.hypot(wall.to[0] - wall.from[0], wall.to[1] - wall.from[1]);
}

// ------------------------------------------------------------------ the tree
/** The nodes of a type, in the flat's order; with `parent`, only that node's children. */
export function nodes(flat, type, parent = null) {
  return flat.nodes.filter((n) => n.type === type && (parent === null || parent === n.parent));
}

/** The node with that id, or LayoutError if there is none or it is of another type. */
function find(flat, type, nodeId) {
  for (const n of flat.nodes) {
    if (n.id === nodeId) {
      if (n.type === type) return n;
      throw new LayoutError(`'${nodeId}' is a node of type ${n.type}, not ${type}`);
    }
  }
  const known = nodes(flat, type).map((n) => n.id).join(", ") || "none";
  throw new LayoutError(`there is no ${type} with the id '${nodeId}'. There is: ${known}`);
}

const NEEDS = { wall: ["from", "to", "thickness"], opening: ["parent", "kind", "offset", "width", "height"],
                room: ["outline", "floor_colour"], object: ["kind", "position", "size", "colour"],
                recess: ["parent", "position", "size"] };

/** Throws a LayoutError that names the first thing a flat written by hand lacks or has twice.
Only what would otherwise fail without saying why is looked at: layout.py's check does the rest,
and is not here yet. */
export function mustBeThere(flat) {
  for (const key of ["name", "ceiling_height", "wall_colour"]) if (flat[key] === undefined) throw new LayoutError(`the flat has no ${key}`);
  const ids = new Map(), kinds = [...CATALOGUE.keys()];   // id -> type
  for (const n of flat.nodes) {
    if (!Object.hasOwn(NEEDS, n.type)) throw new LayoutError(`node ${n.id} has the type ${n.type}; there is wall, opening, room, object and recess`);
    if (typeof n.id !== "string" || !n.id) throw new LayoutError(`${n.type === "object" ? "an" : "a"} ${n.type} has no id`);
    if (ids.has(n.id)) throw new LayoutError(`two nodes have the id ${n.id}`);
    ids.set(n.id, n.type);
    for (const key of NEEDS[n.type]) if (n[key] === undefined || n[key] === null) throw new LayoutError(`${n.type} ${n.id} has no ${key}`);
    if (n.type === "object" && !CATALOGUE.has(n.kind)) throw new LayoutError(`object ${n.id} is of the kind ${n.kind}; the kinds are ${kinds.join(", ")}`);
  }
  for (const n of flat.nodes) {
    if (n.parent === undefined) continue;
    if (!ids.has(n.parent)) throw new LayoutError(`${n.type} ${n.id} has the parent ${n.parent}, and there is no such node`);
    const must = { opening: "wall", object: "object", recess: "object" }[n.type];   // a wall and a room have no parent
    if (ids.get(n.parent) !== must) throw new LayoutError(must ? `${n.type} ${n.id} has the parent ${n.parent}, which is ${ids.get(n.parent) === "opening" ? "an" : "a"} ${ids.get(n.parent)}; it must be ${must === "object" ? "an" : "a"} ${must}`
                                                                  : `${n.type} ${n.id} has a parent, and a ${n.type} has none`);
  }
}

/** The flat with every value that may be left out filled in, as docs/flat-format.md says them:
an opening's sill, a door's hinge and side, an object's label, rotation, elevation and built_in,
a recess's elevation, a room's name, the notes. Nothing is checked here: what is wrong stays wrong. */
export function filled(flat) {
  const fill = (n) => {
    if (n.type === "opening") {
      return { sill: 0, ...(n.kind === "door" ? { hinge: "from", opens: "left" } : {}), ...n };
    }
    if (n.type === "object") {
      const o = { label: n.kind, rotation: 0, elevation: 0, built_in: false, ...n };
      return { ...o, rotation: modulo(o.rotation, 360) };
    }
    if (n.type === "recess") return { elevation: 0, ...n };
    if (n.type === "room") return { name: n.id, ...n };
    return n;
  };
  return { notes: "", ...flat, nodes: (flat.nodes ?? []).map(fill) };
}

/** An object as it stands in the flat, whatever it is attached to: `position`, `rotation` and
`elevation` on the plan and above the floor, with `on` (the objects it is attached to, nearest
first). */
export function placed(flat, obj) {
  if (obj.parent === undefined) return { ...obj, on: [] };
  const p = placed(flat, find(flat, "object", obj.parent));
  const [x, y] = turn(...obj.position, p.rotation);
  return { ...obj, position: [p.position[0] + x, p.position[1] + y],
           rotation: modulo(p.rotation + obj.rotation, 360), elevation: p.elevation + obj.elevation,
           on: [p.id, ...p.on] };
}

/** [xmin, ymin, xmax, ymax] of the walls and room outlines; of the objects, if there are neither. */
export function bounds(flat) {
  let pts = [...nodes(flat, "wall").flatMap(wallFootprint), ...nodes(flat, "room").flatMap((r) => r.outline)];
  if (!pts.length) pts = nodes(flat, "object").flatMap((o) => footprint(placed(flat, o)));
  if (!pts.length) pts = [[0, 0], [1000, 1000]];
  // Not Math.min(...xs): a flat may have more corners than a call takes arguments.
  let [xmin, ymin] = pts[0], [xmax, ymax] = pts[0];
  for (const [x, y] of pts) {
    if (x < xmin) xmin = x;
    if (y < ymin) ymin = y;
    if (x > xmax) xmax = x;
    if (y > ymax) ymax = y;
  }
  return [xmin, ymin, xmax, ymax];
}

/** The parts an object is built from: its own, else its kind's, else one box. */
export function partsOf(obj) {
  if (obj.parts?.length) return obj.parts; // an empty list is none
  const usual = CATALOGUE.get(obj.kind).parts; // a kind that is not in the catalogue fails here
  return usual?.length ? usual : WHOLE;
}
