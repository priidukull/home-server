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
names of the values are the flat's JSON's (`built_in`, `floor_colour`), not TypeScript's.
*/

import type { Flat, FlatObject, Kind, Node, NodeOf, Part, Placed, Point, Unchecked, Wall, WrittenFlat, WrittenNode } from "./types.ts";

// kind: {"built_in": a feature of the flat unless said otherwise, "parts": its shape (without
// them it is a plain box)}. A kind has no size or colour of its own, and neither has a wall
// or a floor: each is given with the thing, so no flat gets guessed values.
import catalogue from "../apartment_server/catalogue.json" with { type: "json" };

const CATALOGUE = new Map<string, Kind>(Object.entries(catalogue as unknown as Record<string, Kind>)); // a Map, so that no kind is found that the file doesn't have ("constructor")

const WHOLE: Part[] = [{ shape: "box", from: [0, 0, 0], to: [1, 1, 1] }]; // the shape of a kind without parts

/** What is wrong with a flat or an edit, in words for whoever asked. */
export class LayoutError extends Error {
  name = "LayoutError";
}

// ------------------------------------------------------------------ small geometry
/** The point turned counterclockwise about the origin. */
function turn(x: number, y: number, degrees: number): Point {
  const c = Math.cos(degrees * (Math.PI / 180)), s = Math.sin(degrees * (Math.PI / 180));
  return [x * c - y * s, x * s + y * c];
}

/** `a` modulo `b` for b > 0, never below zero (JavaScript's % takes the sign of `a`). */
function modulo(a: number, b: number): number {
  const r = a % b;
  return r < 0 ? r + b : r === 0 ? 0 : r; // also no -0
}

/** The four corners of an object's footprint on the plan, counterclockwise. */
function footprint(obj: Pick<FlatObject, "position" | "size" | "rotation">): Point[] {
  const [cx, cy] = obj.position, [w, d] = obj.size;
  return [[-w / 2, -d / 2], [w / 2, -d / 2], [w / 2, d / 2], [-w / 2, d / 2]].map(([px, py]): Point => {
    const [x, y] = turn(px, py, obj.rotation);
    return [cx + x, cy + y];
  });
}

/** The rectangle a wall covers. It reaches half its thickness past each end, as it is built,
to fill corners. */
function wallFootprint(wall: Wall): Point[] {
  const [x1, y1] = wall.from, [x2, y2] = wall.to;
  const length = Math.hypot(x2 - x1, y2 - y1);
  const ux = (x2 - x1) / length, uy = (y2 - y1) / length;
  const nx = -uy, ny = ux, t = wall.thickness / 2;
  const a = -t, b = length + t;
  return [[x1 + ux * a - nx * t, y1 + uy * a - ny * t], [x1 + ux * b - nx * t, y1 + uy * b - ny * t],
          [x1 + ux * b + nx * t, y1 + uy * b + ny * t], [x1 + ux * a + nx * t, y1 + uy * a + ny * t]];
}

export function wallLength(wall: Wall): number {
  return Math.hypot(wall.to[0] - wall.from[0], wall.to[1] - wall.from[1]);
}

// ------------------------------------------------------------------ the tree
/** The nodes of a type, in the flat's order; with `parent`, only that node's children. */
export function nodes<T extends Node["type"]>(flat: Pick<Flat, "nodes">, type: T, parent: string | null = null): NodeOf<T>[] {
  return flat.nodes.filter((n): n is NodeOf<T> => n.type === type && (parent === null || parent === (n as { parent?: string }).parent));
}

/** The node with that id, or LayoutError if there is none or it is of another type. */
function find<T extends Node["type"]>(flat: Pick<Flat, "nodes">, type: T, nodeId: string): NodeOf<T> {
  for (const n of flat.nodes) {
    if (n.id === nodeId) {
      if (n.type === type) return n as NodeOf<T>;
      throw new LayoutError(`'${nodeId}' is a node of type ${n.type}, not ${type}`);
    }
  }
  const known = nodes(flat, type).map((n) => n.id).join(", ") || "none";
  throw new LayoutError(`there is no ${type} with the id '${nodeId}'. There is: ${known}`);
}

const NEEDS: Record<Node["type"], string[]> = { wall: ["from", "to", "thickness"], opening: ["parent", "kind", "offset", "width", "height"],
                room: ["outline", "floor_colour"], object: ["kind", "position", "size", "colour"],
                recess: ["parent", "position", "size"] };

/** Throws a LayoutError that names the first thing a flat written by hand lacks or has twice.
Only what would otherwise fail without saying why is looked at: layout.py's check does the rest,
and is not here yet. */
export function mustBeThere(flat: Unchecked): void {
  for (const key of ["name", "ceiling_height", "wall_colour"]) if (flat[key] === undefined) throw new LayoutError(`the flat has no ${key}`);
  const ids = new Map<string, string>(), kinds = [...CATALOGUE.keys()];   // id -> type
  for (const n of flat.nodes) {
    if (!Object.hasOwn(NEEDS, n.type)) throw new LayoutError(`node ${n.id} has the type ${n.type}; there is wall, opening, room, object and recess`);
    if (typeof n.id !== "string" || !n.id) throw new LayoutError(`${n.type === "object" ? "an" : "a"} ${n.type} has no id`);
    if (ids.has(n.id)) throw new LayoutError(`two nodes have the id ${n.id}`);
    ids.set(n.id, n.type);
    for (const key of NEEDS[n.type as Node["type"]]) if (n[key] === undefined || n[key] === null) throw new LayoutError(`${n.type} ${n.id} has no ${key}`);
    if (n.type === "object" && !CATALOGUE.has(n.kind)) throw new LayoutError(`object ${n.id} is of the kind ${n.kind}; the kinds are ${kinds.join(", ")}`);
  }
  for (const n of flat.nodes) {
    if (n.parent === undefined) continue;
    if (!ids.has(n.parent)) throw new LayoutError(`${n.type} ${n.id} has the parent ${n.parent}, and there is no such node`);
    const must = ({ opening: "wall", object: "object", recess: "object" } as Record<string, string | undefined>)[n.type];   // a wall and a room have no parent
    if (ids.get(n.parent) !== must) throw new LayoutError(must ? `${n.type} ${n.id} has the parent ${n.parent}, which is ${ids.get(n.parent) === "opening" ? "an" : "a"} ${ids.get(n.parent)}; it must be ${must === "object" ? "an" : "a"} ${must}`
                                                                  : `${n.type} ${n.id} has a parent, and a ${n.type} has none`);
  }
}

/** The flat with every value that may be left out filled in, as docs/flat-format.md says them:
an opening's sill, a door's hinge and side, an object's label, rotation, elevation and built_in,
a recess's elevation, a room's name, the notes. Nothing is checked here: what is wrong stays wrong. */
export function filled(flat: WrittenFlat): Flat {
  const fill = (n: WrittenNode): Node => {
    if (n.type === "opening") {
      return { sill: 0, ...(n.kind === "door" ? { hinge: "from", opens: "left" } as const : {}), ...n };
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
export function placed(flat: Pick<Flat, "nodes">, obj: FlatObject): Placed {
  if (obj.parent === undefined) return { ...obj, on: [] };
  const p = placed(flat, find(flat, "object", obj.parent));
  const [x, y] = turn(...obj.position, p.rotation);
  return { ...obj, position: [p.position[0] + x, p.position[1] + y],
           rotation: modulo(p.rotation + obj.rotation, 360), elevation: p.elevation + obj.elevation,
           on: [p.id, ...p.on] };
}

/** [xmin, ymin, xmax, ymax] of the walls and room outlines; of the objects, if there are neither. */
export function bounds(flat: Pick<Flat, "nodes">): [xmin: number, ymin: number, xmax: number, ymax: number] {
  let pts: Point[] = [...nodes(flat, "wall").flatMap(wallFootprint), ...nodes(flat, "room").flatMap((r) => r.outline)];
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
export function partsOf(obj: Pick<FlatObject, "kind" | "parts">): Part[] {
  if (obj.parts?.length) return obj.parts; // an empty list is none
  const usual = CATALOGUE.get(obj.kind)!.parts; // a kind that is not in the catalogue fails here
  return usual?.length ? usual : WHOLE;
}
