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
names of the values are the same here as in the flat's JSON (`builtIn`, `floorColour`).
*/

import type { Flat, FlatObject, Kind, Node, NodeOf, Opening, Part, Placed, Point, Recess, Room, Triple, Wall } from "./types.ts";

// kind: {"parts": its shape (without them it is a plain box)}. A kind has no size or colour of
// its own, and neither has a wall or a floor: each is given with the thing, so no flat gets
// guessed values.
import catalogue from "./catalogue.json" with { type: "json" };

const CATALOGUE = new Map<string, Kind>(Object.entries(catalogue as unknown as Record<string, Kind>)); // a Map, so that no kind is found that the file doesn't have ("constructor")

const WHOLE: Part[] = [{ shape: "box", from: [0, 0, 0], to: [1, 1, 1] }]; // the shape of a kind without parts

/** What is wrong with a flat, in words for whoever wrote it. */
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

/** The rectangle a wall (or the stretch from `start` to `end` mm along it) covers. The whole wall
reaches half its thickness past each end, as it is built, to fill corners. */
function wallFootprint(wall: Wall, start?: number, end?: number): Point[] {
  const [x1, y1] = wall.from, [x2, y2] = wall.to;
  const length = wallLength(wall);
  const ux = (x2 - x1) / length, uy = (y2 - y1) / length;
  const nx = -uy, ny = ux, t = wall.thickness / 2;
  const a = start ?? -t, b = end ?? length + t;
  return [[x1 + ux * a - nx * t, y1 + uy * a - ny * t], [x1 + ux * b - nx * t, y1 + uy * b - ny * t],
          [x1 + ux * b + nx * t, y1 + uy * b + ny * t], [x1 + ux * a + nx * t, y1 + uy * a + ny * t]];
}

export function wallLength(wall: Wall): number {
  return Math.hypot(wall.to[0] - wall.from[0], wall.to[1] - wall.from[1]);
}

/** Whether two convex polygons overlap by more than `slack` mm (separating axes). */
function overlap(p: Point[], q: Point[], slack = 1): boolean {
  for (const poly of [p, q]) {
    for (let i = 0; i < poly.length; i++) {
      const [x1, y1] = poly[i], [x2, y2] = poly[(i + 1) % poly.length];
      const n = Math.hypot(y2 - y1, x1 - x2);
      if (n < 1e-9) continue;
      const nx = (y2 - y1) / n, ny = (x1 - x2) / n;
      const along = (poly: Point[]) => poly.map(([x, y]) => x * nx + y * ny);
      const a = along(p), b = along(q);
      if (Math.min(...a) >= Math.max(...b) - slack || Math.min(...b) >= Math.max(...a) - slack) return false;
    }
  }
  return true;
}

/** Whether a point is inside a polygon (even-odd rule). */
function inside([x, y]: Point, outline: Point[]): boolean {
  let hit = false;
  outline.forEach(([x1, y1], i) => {
    const [x2, y2] = outline[(i + 1) % outline.length];
    if ((y1 > y) !== (y2 > y) && x < x1 + (y - y1) * (x2 - x1) / (y2 - y1)) hit = !hit;
  });
  return hit;
}

/** The numbers' sum, with what each addition rounds off kept and added at the end (Neumaier's
way). Where large terms cancel, adding them one by one could give an outline's area the other
sign, or none. */
export function sum(numbers: Iterable<number>): number {
  let total = 0, lost = 0;
  for (const x of numbers) {
    const t = total + x;
    lost += Math.abs(total) >= Math.abs(x) ? (total - t) + x : (x - t) + total;
    total = t;
  }
  return lost && Number.isFinite(lost) ? total + lost : total;
}

/** Twice the polygon's area, above zero if its corners run counterclockwise. */
export function signed(outline: Point[]): number {
  return sum(outline.map((p, i) => {
    const q = outline[(i + 1) % outline.length];
    return p[0] * q[1] - q[0] * p[1];
  }));
}

/** The area in front of and behind a door in that wall that should stay free: its width each way. */
function doorClearance(wall: Wall, opening: Opening): Point[] {
  return wallFootprint({ ...wall, thickness: wall.thickness + 2 * opening.width }, opening.offset, opening.offset + opening.width);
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

// ------------------------------------------------------------------ checking
const TINY = 1e-6; // mm: a size must be above this, or there is nothing to build
const COLOUR = /^#[0-9a-fA-F]{6}$/;
const ID = /^[a-z0-9][a-z0-9-]*$/;
const OPENING_KINDS = ["door", "window", "gap"];
const SIDES = ["width", "depth", "height"];

/** A flat or a node as it comes from a file, before check has looked at it: any value may be missing or wrong. */
type Raw = Record<string, unknown>;
type RawNode = Raw & { id: string };
const isRaw = (v: unknown): v is Raw => typeof v === "object" && v !== null && !Array.isArray(v);
const a = (type: unknown) => (type === "object" || type === "opening" ? `an ${type}` : `a ${type}`);
const said = (v: number) => String(+v.toPrecision(6)); // a number in a message: 2400, not 2400.0000000001

function number(v: unknown, what: string): number {
  if (typeof v !== "number" || !Number.isFinite(v)) throw new LayoutError(`${what} must be a finite number`);
  return v;
}

function list(v: unknown, count: number, what: string): number[] {
  if (!Array.isArray(v) || v.length !== count) throw new LayoutError(`${what} must be ${count} numbers`);
  return v.map((n) => number(n, what));
}

function point(v: unknown, what: string): Point {
  if (!Array.isArray(v) || v.length !== 2) throw new LayoutError(`${what} must be [x, y] in millimetres`);
  return [number(v[0], what), number(v[1], what)];
}

function colour(v: unknown, what: string): string {
  if (typeof v !== "string" || !COLOUR.test(v)) throw new LayoutError(`${what} must be a colour like #c8a87a`);
  return v.toLowerCase();
}

function text(v: unknown, what: string): string {
  if (typeof v !== "string") throw new LayoutError(`${what} must be text`);
  return v;
}

/** A number above zero; `unit` is what the message measures it in. */
function size(v: unknown, what: string, unit = " mm"): number {
  const n = number(v, what);
  if (n <= TINY) throw new LayoutError(`${what} must be above zero, it is ${said(n)}${unit}`);
  return n;
}

/** LayoutError if a value is given as null: what is not known is left out, never written as null. `of` names whose values they are. */
function noNull(values: Raw, of: string): void {
  for (const [key, v] of Object.entries(values)) if (v === null) throw new LayoutError(`${of} ${key} is null: leave it out, or give it a value`);
}

/** A clean copy of an object's own shape, or LayoutError. `of` names the object. */
function checkParts(parts: unknown, of: string): Part[] {
  if (!Array.isArray(parts) || !parts.every(isRaw)) throw new LayoutError(`${of}'s parts must be a list of parts`);
  return parts.map((p: Raw, n): Part => {
    const what = `${of}'s part ${n + 1}`;
    const radius = () => size(p.radius, `${what}'s radius`, "");
    if (p.shape === "box") {
      const from = list(p.from, 3, `${what}'s from`), to = list(p.to, 3, `${what}'s to`);
      from.forEach((v, i) => {
        if (Math.abs(v - to[i]) <= TINY) throw new LayoutError(`${what} (a box) has no size along ${"xyz"[i]}: its from and to are both ${said(v)} there`);
      });
      return { shape: "box", from: from.map((v, i) => Math.min(v, to[i])) as Triple, to: from.map((v, i) => Math.max(v, to[i])) as Triple };
    }
    if (p.shape === "cylinder") {
      const bottom = number(p.bottom, `${what}'s bottom`), top = number(p.top, `${what}'s top`);
      if (Math.abs(top - bottom) <= TINY) throw new LayoutError(`${what} (a cylinder) has no height: its bottom and top are both ${said(top)}`);
      return { shape: "cylinder", centre: list(p.centre, 2, `${what}'s centre`) as Point, bottom: Math.min(bottom, top), top: Math.max(bottom, top), radius: radius() };
    }
    if (p.shape === "ball") return { shape: "ball", centre: list(p.centre, 3, `${what}'s centre`) as Triple, radius: radius() };
    throw new LayoutError(`${what}'s shape must be one of: box, cylinder, ball`);
  });
}

function cleanObject(n: RawNode): FlatObject {
  const what = `object ${n.id}`;
  if (typeof n.kind !== "string" || !CATALOGUE.has(n.kind)) throw new LayoutError(`${what}'s kind must be one of: ${[...CATALOGUE.keys()].join(", ")}`);
  if (!Array.isArray(n.size) || n.size.length !== 3) throw new LayoutError(`${what} needs its size: [width, depth, height] in millimetres`);
  const builtIn = n.builtIn ?? false;
  if (typeof builtIn !== "boolean") throw new LayoutError(`${what}'s builtIn must be true or false`);
  const parts = checkParts(n.parts ?? [], what);
  return {
    id: n.id, type: "object",
    ...(n.parent === undefined ? {} : { parent: n.parent as string }), // without one it stands on the floor; check looks at what it names
    kind: n.kind, label: text(n.label ?? n.kind, `${what}'s label`),
    position: point(n.position, `${what}'s position`),
    size: n.size.map((s, i) => size(s, `${what}'s ${SIDES[i]}`)) as Triple,
    rotation: modulo(number(n.rotation ?? 0, `${what}'s rotation`), 360),
    elevation: number(n.elevation ?? 0, `${what}'s elevation`),
    colour: colour(n.colour, `${what}'s colour`),
    builtIn: builtIn,
    ...(parts.length ? { parts } : {}), // its own shape; without one, its kind's
  };
}

function cleanWall(n: RawNode): Wall {
  const wall: Wall = { id: n.id, type: "wall", from: point(n.from, `wall ${n.id}'s start`), to: point(n.to, `wall ${n.id}'s end`),
                       thickness: size(n.thickness, `wall ${n.id}'s thickness`) };
  if (n.colour !== undefined) wall.colour = colour(n.colour, `wall ${n.id}'s colour`); // a wall of its own colour, e.g. bare brick
  if (wallLength(wall) <= TINY) throw new LayoutError(`wall ${n.id} has no length: it starts and ends at the same point`);
  return wall;
}

function cleanOpening(n: RawNode): Opening {
  const what = `opening ${n.id}`;
  if (!OPENING_KINDS.includes(n.kind as string)) throw new LayoutError(`${what}'s kind must be one of: ${OPENING_KINDS.join(", ")}`);
  const opening: Opening = { id: n.id, type: "opening", parent: n.parent as string, kind: n.kind as Opening["kind"],
                             offset: number(n.offset, `${what}'s offset`), width: size(n.width, `${what}'s width`),
                             height: size(n.height, `${what}'s height`), sill: number(n.sill ?? 0, `${what}'s sill`) };
  if (opening.kind === "door") { // how its leaf hangs; nothing else has one
    const hinge = n.hinge ?? "from", opens = n.opens ?? "left";
    if ((hinge !== "from" && hinge !== "to") || (opens !== "left" && opens !== "right")) {
      throw new LayoutError(`door ${n.id}: hinge must be from or to (the end of the opening the leaf hangs at), `
        + "and opens must be left or right (of the wall, seen from its `from` end to its `to` end)");
    }
    Object.assign(opening, { hinge, opens });
  }
  return opening;
}

function cleanRoom(n: RawNode): Room {
  if (!Array.isArray(n.outline) || n.outline.length < 3) throw new LayoutError(`room ${n.id} needs an outline of at least three [x, y] corners`);
  const room: Room = { id: n.id, type: "room", name: text(n.name ?? n.id, `room ${n.id}'s name`),
                       outline: n.outline.map((p) => point(p, `a corner of room ${n.id}`)),
                       floorColour: colour(n.floorColour, `room ${n.id}'s floorColour`) };
  if (Math.abs(signed(room.outline)) / 2 <= TINY) throw new LayoutError(`room ${n.id} has no area: its corners lie on one line, or its outline crosses itself`);
  return room;
}

function cleanRecess(n: RawNode): Recess {
  const what = `recess ${n.id}`;
  if (!Array.isArray(n.size) || n.size.length !== 3) throw new LayoutError(`${what} needs its size: [width, depth, height] in millimetres`);
  return { id: n.id, type: "recess", parent: n.parent as string, position: point(n.position, `${what}'s position`),
           size: n.size.map((s, i) => size(s, `${what}'s ${SIDES[i]}`)) as Triple,
           elevation: number(n.elevation ?? 0, `${what}'s elevation`) };
}

const CLEAN: Record<Node["type"], (n: RawNode) => Node> = { wall: cleanWall, opening: cleanOpening, room: cleanRoom, object: cleanObject, recess: cleanRecess };
// The type of a node's parent. An opening needs its wall and a recess its object; an object without a parent stands on the floor.
const PARENT: Partial<Record<Node["type"], Node["type"]>> = { opening: "wall", object: "object", recess: "object" };

/** A clean copy of a whole flat (it shares nothing with `data`), with every value that may be left
out filled in as docs/flat-format.md says them; or LayoutError saying what is wrong with it.

Refused is only what could not be built: a flat without a name, a value of the wrong type or given as null, an id
twice, a parent that does not exist or is of the wrong type, an object attached to itself, a size
that is not a finite number above zero, a wall without length, an opening that does not fit in its
wall, a room without an area. What only looks wrong is for warnings to say. */
export function check(data: unknown): Flat {
  if (!isRaw(data)) throw new LayoutError("the flat must be a JSON object");
  noNull(data, "the flat's");
  const raw = data.nodes ?? [];
  if (!Array.isArray(raw)) throw new LayoutError("the flat's nodes must be a list");
  if (typeof data.name !== "string" || !data.name.trim()) throw new LayoutError("the flat needs a name: any text, it is the page's title");
  const flat: Flat = { name: data.name, notes: text(data.notes ?? "", "notes"), ceilingHeight: size(data.ceilingHeight, "ceilingHeight"),
                       wallColour: colour(data.wallColour, "wallColour"), nodes: [] };
  if (data.trimColour !== undefined) flat.trimColour = colour(data.trimColour, "trimColour");
  const byId = new Map<string, Node>();
  for (const n of raw) {
    if (!isRaw(n) || typeof n.type !== "string" || !Object.hasOwn(CLEAN, n.type)) throw new LayoutError(`every node needs a type, one of: ${Object.keys(CLEAN).join(", ")}`);
    const id = n.id;
    if (typeof id !== "string" || !ID.test(id)) throw new LayoutError(`every ${n.type} needs an id of lower-case letters, digits or hyphens, not starting with a hyphen`);
    if (byId.has(id)) throw new LayoutError(`two nodes have the id ${id}: ${a(byId.get(id)!.type)} and ${a(n.type)}. An id is unique among all nodes`);
    noNull(n, `${n.type} ${id}'s`);
    const must = PARENT[n.type as Node["type"]];
    if (!must && n.parent !== undefined) throw new LayoutError(`${n.type} ${id} has a parent, and ${a(n.type)} has none`);
    const node = CLEAN[n.type as Node["type"]]({ ...n, id });
    byId.set(id, node);
    flat.nodes.push(node);
  }
  for (const n of flat.nodes) {
    const must = PARENT[n.type];
    if (must && "parent" in n && byId.get(n.parent as string)?.type !== must) {
      const known = nodes(flat, must).map((m) => m.id).join(", ") || "none";
      throw new LayoutError(`${n.type} ${n.id} needs as its parent the id of ${a(must)}; ${JSON.stringify(n.parent)} is not one. There is: ${known}`);
    }
  }
  for (const n of nodes(flat, "object")) {
    const trail = [n.id];
    for (let at = n; at.parent !== undefined;) {
      at = find(flat, "object", at.parent);
      if (trail.includes(at.id)) {
        throw new LayoutError(`object ${n.id} would be attached to itself (${[...trail, at.id].join(" on ")}). Attach one of them to another object, or to none`);
      }
      trail.push(at.id);
    }
  }
  for (const op of nodes(flat, "opening")) {
    const wall = find(flat, "wall", op.parent), length = wallLength(wall), end = op.offset + op.width, top = op.sill + op.height;
    const fix = `Move or shrink opening ${op.id}, or remove it.`;
    if (op.offset < 0 || end > length + TINY) {
      throw new LayoutError(`opening ${op.id} does not fit in wall ${wall.id}: it runs from ${said(op.offset)} to ${said(end)} mm along the wall, which is ${said(length)} mm long. ${fix}`);
    }
    if (op.sill < 0 || top > flat.ceilingHeight + TINY) {
      throw new LayoutError(`opening ${op.id} does not fit in wall ${wall.id}: it reaches from ${said(op.sill)} to ${said(top)} mm above the floor, and the wall is ${said(flat.ceilingHeight)} mm high. ${fix}`);
    }
  }
  return flat;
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
  let pts: Point[] = [...nodes(flat, "wall").flatMap((w) => wallFootprint(w)), ...nodes(flat, "room").flatMap((r) => r.outline)];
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

// ------------------------------------------------------------------ what to warn about
/** Things a person would want to know of a checked flat: furniture that overlaps, goes through a
wall, stands in a door's way, is in no room or does not fit under the ceiling. */
export function warnings(flat: Flat): string[] {
  const out: string[] = [];
  const objs = nodes(flat, "object").map((o) => placed(flat, o)), feet = objs.map(footprint);
  const rooms = nodes(flat, "room");
  // Of each wall, once, what every object is held against: where it stands, its openings, and the room its doors need.
  const walls = nodes(flat, "wall").map((w) => {
    const openings = nodes(flat, "opening", w.id).sort((o, p) => o.offset - p.offset);
    return { w, openings, foot: wallFootprint(w), length: wallLength(w),
             doors: openings.filter((o) => o.kind === "door").map((o) => ({ id: o.id, clear: doorClearance(w, o) })) };
  });
  objs.forEach((a, i) => {
    const fa = feet[i], za = [a.elevation, a.elevation + a.size[2]];
    if (!rooms.some((room) => inside(a.position, room.outline))) out.push(`${a.id} is not inside any room`);
    if (za[0] < -1 || za[1] > flat.ceilingHeight + 1) {
      out.push(`${a.id} reaches from ${said(za[0])} to ${said(za[1])} mm above the floor; the ceiling is at ${said(flat.ceilingHeight)} mm`);
    }
    for (const { w, openings, foot, length } of walls) {
      if (!overlap(fa, foot)) continue;
      // The wall is solid between the openings the object fits through in height, and half its thickness past each end, as it is built.
      const solid: [number, number][] = [];
      let at = -w.thickness / 2;
      for (const o of openings) {
        if (o.sill > za[0] || za[1] > o.sill + o.height) continue;
        solid.push([at, o.offset]);
        at = Math.max(at, o.offset + o.width);
      }
      solid.push([at, length + w.thickness / 2]);
      if (solid.some(([s, e]) => e - s > 1 && overlap(fa, wallFootprint(w, s, e)))) out.push(`${a.id} goes through wall ${w.id}`);
    }
    if (a.kind !== "rug") {
      for (const { doors } of walls) {
        for (const door of doors) if (overlap(fa, door.clear)) out.push(`${a.id} stands in the way of door ${door.id}`);
      }
    }
    for (let j = i + 1; j < objs.length; j++) {
      const b = objs[j];
      if (a.kind === "rug" || b.kind === "rug") continue;
      if (b.on.includes(a.id) || a.on.includes(b.id)) continue; // one is attached to the other, as its owner put it
      const zb = [b.elevation, b.elevation + b.size[2]];
      if (za[0] < zb[1] - 1 && zb[0] < za[1] - 1 && overlap(fa, feet[j])) out.push(`${a.id} and ${b.id} overlap`);
    }
  });
  return out;
}

/** The parts an object is built from: its own, else its kind's, else one box. */
export function partsOf(obj: Pick<FlatObject, "kind" | "parts">): Part[] {
  if (obj.parts?.length) return obj.parts; // an empty list is none
  const usual = CATALOGUE.get(obj.kind)!.parts; // a kind that is not in the catalogue fails here
  return usual?.length ? usual : WHOLE;
}
