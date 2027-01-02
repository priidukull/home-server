/* The scene the page shows, made from a flat (layout.ts's data).

build(flat) gives one mesh per floor, ceiling, wall, window pane and object, and one per
wall for its doors and window frames, with lengths in metres. The shapes are simple enough
to mesh here: boxes (with box-shaped recesses), upright cylinders, balls, walls with
rectangular holes and floors with any outline. A mesh is {vertices: [[x, y, z], ...], faces: [[a, b, c], ...]}: its corners,
and triangles as three of their numbers, counterclockwise seen from outside.

What a flat's data does not say is drawn one way for all flats (the sizes below): a door as
a lining with a leaf standing open, a window as a frame with a sill board and, if it is
wide, a post in the middle.
*/

import * as layout from "./layout.ts";
import type { Camera, Face, Flat, FlatObject, Mesh, Opening, Part, Point, Recess, Scene, SceneObject, Vertex, Wall } from "./types.ts";

/** A box to take out of another: its lowest and its highest corner. */
type Hole = [low: Vertex, high: Vertex];

export const FLOOR_THICKNESS = 100.0;
export const GLASS_THICKNESS = 20.0;
export const GLASS = "#bcd9e8"; // a window pane's colour; the page shows the material "glass" see-through
export const LINING = 45.0; // how wide a door's lining and a window's frame are, seen from the front
export const PROUD = 12.0; // how far a door's lining stands out of the wall on each side
export const LEAF = 40.0; // a door leaf's thickness
export const TWO_LEAVES = 1300.0; // a door wider than this has two leaves
export const WINDOW_DEPTH = 70.0; // a window frame's depth, in the middle of its wall
export const POST = 1000.0; // a window wider than this has a post in the middle
export const SILL: [thickness: number, reach: number] = [30.0, 40.0]; // a window's sill board: its thickness, and how far it reaches past the wall and the opening
export const EYE = 1600.0; // mm above the floor: where the page's walk starts
export const LOW = 100.0; // mm: what stands on the floor and is no higher lies on it, as a rug does
export const AROUND = 32; // the sides of a cylinder; a ball has as many round its middle
export const EDGE = 1e-6; // mm: a recess that comes this near a box's face reaches it
export const LARGEST = 1e9; // mm: beyond this a number says nothing about a flat, and the page's numbers lose their detail

// ------------------------------------------------------------------ meshes
function box(x0: number, y0: number, z0: number, x1: number, y1: number, z1: number): Mesh {
  return {
    vertices: [[x0, y0, z0], [x1, y0, z0], [x1, y1, z0], [x0, y1, z0], [x0, y0, z1], [x1, y0, z1], [x1, y1, z1], [x0, y1, z1]],
    faces: [[0, 2, 1], [0, 3, 2], [4, 5, 6], [4, 6, 7], [0, 1, 5], [0, 5, 4], [1, 2, 6], [1, 6, 5], [2, 3, 7], [2, 7, 6],
            [3, 0, 4], [3, 4, 7]],
  };
}

/** The corners of a circle in a level plane, counterclockwise from its east. */
function ring(cx: number, cy: number, radius: number, z: number): Vertex[] {
  return Array.from({ length: AROUND }, (_, i): Vertex =>
    [cx + radius * Math.cos(2 * Math.PI * i / AROUND), cy + radius * Math.sin(2 * Math.PI * i / AROUND), z]);
}

function cylinder(cx: number, cy: number, z0: number, z1: number, radius: number): Mesh {
  const foot = ring(cx, cy, radius, z0);
  const vertices: Vertex[] = [...foot, ...foot.map(([x, y]): Vertex => [x, y, z1]), [cx, cy, z0], [cx, cy, z1]];
  const faces: Face[] = [];
  for (let i = 0; i < AROUND; i++) {
    const j = (i + 1) % AROUND;
    faces.push([i, j, AROUND + j], [i, AROUND + j, AROUND + i], [2 * AROUND, j, i], [2 * AROUND + 1, AROUND + i, AROUND + j]);
  }
  return { vertices, faces };
}

function ball(cx: number, cy: number, cz: number, radius: number): Mesh {
  const rings = Math.floor(AROUND / 2); // from pole to pole
  const vertices: Vertex[] = [[cx, cy, cz - radius]];
  for (let k = 1; k < rings; k++) {
    const z = -radius * Math.cos(Math.PI * k / rings), r = radius * Math.sin(Math.PI * k / rings);
    vertices.push(...ring(cx, cy, r, cz + z));
  }
  vertices.push([cx, cy, cz + radius]);
  const top = vertices.length - 1, faces: Face[] = [];
  const at = (k: number, i: number) => 1 + (k - 1) * AROUND + i % AROUND;
  for (let i = 0; i < AROUND; i++) {
    faces.push([0, at(1, i + 1), at(1, i)], [top, at(rings - 1, i), at(rings - 1, i + 1)]);
    for (let k = 1; k < rings - 1; k++) {
      faces.push([at(k, i), at(k, i + 1), at(k + 1, i + 1)], [at(k, i), at(k + 1, i + 1), at(k + 1, i)]);
    }
  }
  return { vertices, faces };
}

/** A mesh to be made of four-cornered faces: {vertices, faces, quad}. quad(a, b, c, d) adds one,
its corners counterclockwise seen from outside. A corner is one corner wherever it is met
again: its number goes by its place. */
function welded(): Mesh & { quad: (...corners: Vertex[]) => void } {
  const numbers = new Map<string, number>(), vertices: Vertex[] = [], faces: Face[] = [];
  // As text, since two arrays are never the same key; -0 and 0 are the same text, as they are the same place.
  const number = (corner: Vertex): number => {
    const key = corner.join(",");
    let n = numbers.get(key);
    if (n === undefined) {
      n = vertices.length;
      numbers.set(key, n);
      vertices.push(corner);
    }
    return n;
  };
  const quad = (...corners: Vertex[]) => {
    const [a, b, c, d] = corners.map(number);
    faces.push([a, b, c], [a, c, d]);
  };
  return { vertices, faces, quad };
}

/** The numbers without repeats, smallest first. */
function ascending(numbers: number[]): number[] {
  return [...new Set(numbers)].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0)); // sort() alone would sort them as text
}

/** The box from `low` to `high` (each [x, y, z]) with the holes taken out of it, each a box
[low, high] too. The box is cut into a grid at the holes' faces; a cell of the grid is solid
unless its middle lies in a hole. A hole that does not reach into the box leaves it whole. */
function boxWithout(low: Vertex, high: Vertex, holes: Hole[]): Mesh {
  const AXES = [0, 1, 2];
  const reaching = holes.filter(([from, to]) => AXES.every((a) => from[a] < high[a] - EDGE && to[a] > low[a] + EDGE));
  if (!reaching.length) return box(...low, ...high);
  const cuts = AXES.map((a) => ascending([low[a], high[a],
    ...reaching.flatMap(([from, to]) => [from[a], to[a]]).filter((c) => c > low[a] + EDGE && c < high[a] - EDGE)]));
  const solid = (...cell: number[]): boolean => {
    if (cell.some((n, a) => n < 0 || n >= cuts[a].length - 1)) return false;
    const middle = cell.map((n, a) => (cuts[a][n] + cuts[a][n + 1]) / 2);
    return !reaching.some(([from, to]) => AXES.every((a) => from[a] < middle[a] && middle[a] < to[a]));
  };
  const { vertices, faces, quad } = welded();
  for (let i = 0; i < cuts[0].length - 1; i++) {
    for (let j = 0; j < cuts[1].length - 1; j++) {
      for (let k = 0; k < cuts[2].length - 1; k++) {
        if (!solid(i, j, k)) continue;
        const xa = cuts[0][i], xb = cuts[0][i + 1], ya = cuts[1][j], yb = cuts[1][j + 1], za = cuts[2][k], zb = cuts[2][k + 1];
        if (!solid(i - 1, j, k)) quad([xa, yb, za], [xa, ya, za], [xa, ya, zb], [xa, yb, zb]);
        if (!solid(i + 1, j, k)) quad([xb, ya, za], [xb, yb, za], [xb, yb, zb], [xb, ya, zb]);
        if (!solid(i, j - 1, k)) quad([xa, ya, za], [xb, ya, za], [xb, ya, zb], [xa, ya, zb]);
        if (!solid(i, j + 1, k)) quad([xb, yb, za], [xa, yb, za], [xa, yb, zb], [xb, yb, zb]);
        if (!solid(i, j, k - 1)) quad([xa, ya, za], [xa, yb, za], [xb, yb, za], [xb, ya, za]);
        if (!solid(i, j, k + 1)) quad([xa, ya, zb], [xb, ya, zb], [xb, yb, zb], [xa, yb, zb]);
      }
    }
  }
  return { vertices, faces };
}

function join(meshes: Mesh[]): Mesh {
  const vertices: Vertex[] = [], faces: Face[] = [];
  for (const mesh of meshes) {
    const first = vertices.length;
    for (const [a, b, c] of mesh.faces) faces.push([a + first, b + first, c + first]);
    for (const v of mesh.vertices) vertices.push(v);
  }
  return { vertices, faces };
}

/** The mesh turned counterclockwise about the z axis, then moved. */
function placed(mesh: Mesh, x: number, y: number, z: number, degrees: number): Mesh {
  const c = Math.cos(degrees * (Math.PI / 180)), s = Math.sin(degrees * (Math.PI / 180));
  return { vertices: mesh.vertices.map(([px, py, pz]): Vertex => [x + px * c - py * s, y + px * s + py * c, z + pz]), faces: mesh.faces };
}

/** The meshes put in their wall: from the wall's own frame (x along it from `from`, y across) into the flat's. */
function inWall(meshes: Mesh[], wall: Wall): Mesh[] {
  const [x1, y1] = wall.from, [x2, y2] = wall.to;
  const turn = Math.atan2(y2 - y1, x2 - x1) * (180 / Math.PI);
  return meshes.map((m) => placed(m, x1, y1, 0, turn));
}

/** One part of an object (a box, a cylinder or a ball, by shares of the object's size) in the
object's own frame: x across (-w/2..w/2), y from front (-d/2) to back, z from 0. The holes
([low, high] in that frame) are taken out of a box; a cylinder and a ball stay whole. */
function part(p: Part, w: number, d: number, h: number, holes: Hole[]): Mesh {
  const at = (x: number, y: number, z = 0): Vertex => [(x - 0.5) * w, (y - 0.5) * d, z * h];
  if (p.shape === "box") {
    const a = at(...p.from), b = at(...p.to);
    return holes.length ? boxWithout(a.map((c, n) => Math.min(c, b[n])) as Vertex, a.map((c, n) => Math.max(c, b[n])) as Vertex, holes) : box(...a, ...b);
  }
  const radius = p.radius * Math.min(w, d);
  if (p.shape === "cylinder") {
    const [cx, cy] = at(...p.centre);
    return cylinder(cx, cy, p.bottom * h, p.top * h, radius);
  }
  return ball(...at(...p.centre), radius);
}

/** An object's shape in the flat: its parts, with its recesses (the flat's nodes, each a box
in the object's own frame) taken out of them, turned and put in place. `obj` is as it stands
there (layout.placed). */
export function objectMesh(obj: FlatObject, recesses: Recess[] = []): Mesh {
  const holes = recesses.map(({ position: [x, y], size: [w, d, h], elevation: z }): Hole => [[x - w / 2, y - d / 2, z], [x + w / 2, y + d / 2, z + h]]);
  return placed(join(layout.partsOf(obj).map((p) => part(p, ...obj.size, holes))), ...obj.position, obj.elevation, obj.rotation);
}

/** [the wall with its openings left out, [window panes]]. */
export function wallMeshes(wall: Wall, openings: Opening[], height: number): [wall: Mesh, panes: Mesh[]] {
  const length = layout.wallLength(wall), t = wall.thickness;
  // In the wall's own frame: x along it, y across. Half a thickness longer at each end,
  // so that walls meeting at a corner fill it. The wall's face is cut into a grid at the
  // openings' edges; a cell of the grid is wall unless its middle lies in an opening.
  const xs = ascending([-t / 2, length + t / 2, ...openings.flatMap((o) => [o.offset, o.offset + o.width])]);
  const zs = ascending([0.0, height, ...openings.flatMap((o) => [o.sill, o.sill + o.height])]);
  const solid = (i: number, k: number): boolean => {
    if (i < 0 || i >= xs.length - 1 || k < 0 || k >= zs.length - 1) return false;
    const x = (xs[i] + xs[i + 1]) / 2, z = (zs[k] + zs[k + 1]) / 2;
    return !openings.some((o) => o.offset < x && x < o.offset + o.width && o.sill < z && z < o.sill + o.height);
  };
  const { vertices, faces, quad } = welded();

  const y0 = -t / 2, y1 = t / 2;
  for (let i = 0; i < xs.length - 1; i++) {
    for (let k = 0; k < zs.length - 1; k++) {
      if (!solid(i, k)) continue;
      const xa = xs[i], xb = xs[i + 1], za = zs[k], zb = zs[k + 1];
      quad([xa, y0, za], [xb, y0, za], [xb, y0, zb], [xa, y0, zb]);
      quad([xb, y1, za], [xa, y1, za], [xa, y1, zb], [xb, y1, zb]);
      if (!solid(i - 1, k)) quad([xa, y1, za], [xa, y0, za], [xa, y0, zb], [xa, y1, zb]);
      if (!solid(i + 1, k)) quad([xb, y0, za], [xb, y1, za], [xb, y1, zb], [xb, y0, zb]);
      if (!solid(i, k - 1)) quad([xa, y0, za], [xa, y1, za], [xb, y1, za], [xb, y0, za]);
      if (!solid(i, k + 1)) quad([xa, y0, zb], [xb, y0, zb], [xb, y1, zb], [xa, y1, zb]);
    }
  }
  const panes = openings.filter((o) => o.kind === "window").map((o) =>
    box(o.offset, -GLASS_THICKNESS / 2, o.sill, o.offset + o.width, GLASS_THICKNESS / 2, o.sill + o.height));
  return [inWall([{ vertices, faces }], wall)[0], inWall(panes, wall)];
}

/** The numbers' sum, with what each addition rounds off kept and added at the end (Neumaier's
way, as Python's sum() adds). Where large terms cancel, adding them one by one could give
an outline's area the other sign, or none. */
function sum(numbers: Iterable<number>): number {
  let total = 0, lost = 0;
  for (const x of numbers) {
    const t = total + x;
    lost += Math.abs(total) >= Math.abs(x) ? (total - t) + x : (x - t) + total;
    total = t;
  }
  return lost && Number.isFinite(lost) ? total + lost : total;
}

/** Twice the polygon's area, above zero if its corners run counterclockwise. */
function signed(outline: Point[]): number {
  return sum(outline.map((p, i) => {
    const q = outline[(i + 1) % outline.length];
    return p[0] * q[1] - q[0] * p[1];
  }));
}

/** What stands in a wall's doors and windows: linings, leaves, frames and sills. A gap has nothing. */
export function trimMeshes(wall: Wall, openings: Opening[]): Mesh[] {
  const t = wall.thickness, out: Mesh[] = [];
  for (const o of openings) {
    const a = o.offset, b = o.offset + o.width, z0 = o.sill, z1 = o.sill + o.height;
    if (o.kind === "door") {
      const y = t / 2 + PROUD;
      out.push(box(a, -y, z0, a + LINING, y, z1), box(b - LINING, -y, z0, b, y, z1), box(a + LINING, -y, z1 - LINING, b - LINING, y, z1));
      // A leaf stands open, square to the wall, on the side it opens to; two leaves hang one at each end.
      const leaves = o.width > TWO_LEAVES ? 2 : 1;
      const reach = (o.width - 2 * LINING) / leaves;
      const [ya, yb] = o.opens === "left" ? [t / 2, t / 2 + reach] : [-t / 2 - reach, -t / 2];
      if (leaves === 2 || o.hinge === "from") out.push(box(a + LINING, ya, z0, a + LINING + LEAF, yb, z1 - LINING));
      if (leaves === 2 || o.hinge === "to") out.push(box(b - LINING - LEAF, ya, z0, b - LINING, yb, z1 - LINING));
    } else if (o.kind === "window") {
      const y = WINDOW_DEPTH / 2;
      out.push(box(a, -y, z0, a + LINING, y, z1), box(b - LINING, -y, z0, b, y, z1),
               box(a + LINING, -y, z1 - LINING, b - LINING, y, z1), box(a + LINING, -y, z0, b - LINING, y, z0 + LINING));
      if (o.width > POST) out.push(box((a + b - LINING) / 2, -y, z0 + LINING, (a + b + LINING) / 2, y, z1 - LINING));
      if (z0 >= SILL[0]) { // a window from the floor has no sill board
        out.push(box(a - SILL[1], -t / 2 - SILL[1], z0 - SILL[0], b + SILL[1], t / 2 + SILL[1], z0));
      }
    }
  }
  return inWall(out, wall);
}

/** A polygon cut into triangles (its corners' numbers, counterclockwise), by cutting off
one corner at a time. An outline that crosses itself comes out roughly. */
function triangles(outline: Point[]): Face[] {
  const turn = (a: Point, b: Point, c: Point) => (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0]);
  const left = outline.map((_, i) => i);
  if (signed(outline) < 0) left.reverse(); // now counterclockwise
  const out: Face[] = [];
  while (left.length > 3) {
    const around = (n: number): Face => [left.at(n - 1)!, left[n], left[(n + 1) % left.length]]; // a corner and its neighbours
    let n = left.findIndex((_, n) => {
      const [a, b, c] = around(n), pa = outline[a], pb = outline[b], pc = outline[c];
      return turn(pa, pb, pc) > 0 && !left.some((m) => m !== a && m !== b && m !== c
        && turn(pa, pb, outline[m]) >= 0 && turn(pb, pc, outline[m]) >= 0 && turn(pc, pa, outline[m]) >= 0);
    });
    if (n === -1) n = 0; // no corner can be cut cleanly: cut any
    out.push(around(n));
    left.splice(n, 1);
  }
  out.push(left as Face);
  return out;
}

/** A slab of a room's outline between two heights: its floor, or its ceiling. */
export function slabMesh(outline: Point[], bottom: number, topAt: number): Mesh {
  const n = outline.length;
  const top = triangles(outline);
  const vertices = [...outline.map(([x, y]): Vertex => [x, y, topAt]), ...outline.map(([x, y]): Vertex => [x, y, bottom])];
  const faces = [...top, ...top.map(([a, b, c]): Face => [n + c, n + b, n + a])];
  const counterclockwise = signed(outline) > 0;
  for (let i = 0; i < n; i++) {
    const [a, b] = counterclockwise ? [i, (i + 1) % n] : [(i + 1) % n, i]; // counterclockwise round the outline
    faces.push([n + a, n + b, b], [n + a, b, a]);
  }
  return { vertices, faces };
}

// ------------------------------------------------------------------ the scene
/** The mesh in metres. Throws an Error if a number is too large. */
function inMetres(mesh: Mesh): Mesh {
  if (!mesh.vertices.every((v) => v.every((c) => Number.isFinite(c) && Math.abs(c) < LARGEST))) {
    throw new Error("a size or a position is too large to show");
  }
  return { vertices: mesh.vertices.map((v) => v.map((c) => c / 1000) as Vertex), faces: mesh.faces };
}

function rgb(colour: string): SceneObject["color"] {
  return [1, 3, 5].map((i) => parseInt(colour.slice(i, i + 2), 16) / 255) as SceneObject["color"];
}

/** Where the page's walk starts: in the first room at eye height, looking level towards
the middle of the flat (north, if it stands there). */
function camera(flat: Flat): Camera {
  const [x1, y1, x2, y2] = layout.bounds(flat);
  const cx = (x1 + x2) / 2, cy = (y1 + y2) / 2;
  const rooms = layout.nodes(flat, "room");
  let ox = cx, oy = cy;
  if (rooms.length) {
    const outline = rooms[0].outline;
    ox = sum(outline.map((p) => p[0])) / outline.length;
    oy = sum(outline.map((p) => p[1])) / outline.length;
  }
  const dx = cx - ox, dy = cy - oy, far = Math.hypot(dx, dy);
  return cameraAt([ox, oy], far > 1 ? [dx, dy] : [0.0, 1.0]);
}

/** A camera at eye height over a point of the plan (mm), looking level along a direction: its
target is a metre ahead. */
export function cameraAt([x, y]: Point, [dx, dy]: Point): Camera {
  const far = Math.hypot(dx, dy);
  return { origin: [x / 1000, y / 1000, EYE / 1000], target: [(x + dx / far * 1000) / 1000, (y + dy / far * 1000) / 1000, EYE / 1000],
           up: [0, 0, 1], fov: 45 };
}

/** The flat's scene: {document, camera, objects}, lengths in metres. An object of the flat has
its node's `id`, and `on_floor` if it stands on the floor, attached to nothing and higher than a
rug; what the flat has no object for has a `part`: floor, ceiling, wall, glass or trim
(doors, their linings, window frames and sills). Throws an Error with the reason if the flat
can't be shown (nothing in it, or a number too large). */
export function build(flat: Flat): Scene {
  const things: [label: string, mesh: Mesh, colour: string, material: string, more: Partial<SceneObject>][] = []; // [label, mesh, colour, material, what else the page is told about it]
  const height = flat.ceiling_height, walls = flat.wall_colour;
  const trim = flat.trim_colour === undefined ? walls : flat.trim_colour;
  for (const room of layout.nodes(flat, "room")) {
    things.push([`Floor ${room.name}`, slabMesh(room.outline, -FLOOR_THICKNESS, 0.0), room.floor_colour, "matte", { part: "floor" }]);
    // The page shows a ceiling only to a walker: from above it would hide its room.
    things.push([`Ceiling ${room.name}`, slabMesh(room.outline, height, height + FLOOR_THICKNESS), walls, "matte", { part: "ceiling", ceiling: true }]);
  }
  for (const wall of layout.nodes(flat, "wall")) {
    const openings = layout.nodes(flat, "opening", wall.id);
    const [mesh, panes] = wallMeshes(wall, openings, height);
    things.push([`Wall ${wall.id}`, mesh, wall.colour === undefined ? walls : wall.colour, "matte", { part: "wall" }]);
    // A pane lets daylight in: the page puts a light at it.
    panes.forEach((pane, n) => things.push([`Glass ${wall.id} ${n + 1}`, pane, GLASS, "glass", { part: "glass", daylight: true }]));
    const fittings = trimMeshes(wall, openings);
    if (fittings.length) things.push([`Doors and frames ${wall.id}`, join(fittings), trim, "matte", { part: "trim" }]);
  }
  for (const o of layout.nodes(flat, "object")) {
    // The finish is said outright, never taken from a label: a label is whatever a person typed.
    // What stands on the floor by itself is said to: the page darkens the floor under it, or it would seem to float.
    const stands = o.parent === undefined && o.elevation === 0 && o.size[2] > LOW;
    things.push([o.label, objectMesh(layout.placed(flat, o), layout.nodes(flat, "recess", o.id)), o.colour, "matte", { id: o.id, ...(stands ? { on_floor: true } : {}) }]);
  }
  if (!things.length) throw new Error("the flat has nothing to show");
  const meshes = things.map(([, mesh]) => inMetres(mesh)); // all of them, before anything else can fail
  const objects = things.map(([label, , colour, material, more], n): SceneObject =>
    ({ label, mesh: meshes[n], color: rgb(colour), material, ...more }));
  return { document: flat.name, camera: camera(flat), objects };
}
