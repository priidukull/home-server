/* The data the modules hand to each other, as types: a flat (docs/flat-format.md), the scene
that scene.ts builds of it, and a look (docs/look-format.md). Only types are here, so nothing of
this file reaches the page: the home template takes the modules with their types left out.

The names of the values are the JSON's (`built_in`, `floor_colour`), not TypeScript's.
*/

// ------------------------------------------------------------------ a flat
/** A place on the plan, in millimetres. */
export type Point = [x: number, y: number];
export type Triple = [number, number, number];

/** One part of an object's shape, in shares of the object's size. */
export type Part =
  | { shape: "box"; from: Triple; to: Triple }
  | { shape: "cylinder"; centre: Point; bottom: number; top: number; radius: number }
  | { shape: "ball"; centre: Triple; radius: number };

export interface Wall { id: string; type: "wall"; from: Point; to: Point; thickness: number; colour?: string }
export interface Opening {
  id: string; type: "opening"; parent: string; kind: "door" | "window" | "gap";
  offset: number; width: number; height: number; sill: number;
  hinge?: "from" | "to"; opens?: "left" | "right"; // a door's
}
export interface Room { id: string; type: "room"; name: string; outline: Point[]; floor_colour: string }
export interface FlatObject {
  id: string; type: "object"; parent?: string; kind: string; label: string;
  position: Point; size: Triple; colour: string;
  rotation: number; elevation: number; built_in: boolean; parts?: Part[];
}
/** A box-shaped hole in an object, in the object's own frame. */
export interface Recess { id: string; type: "recess"; parent: string; position: Point; size: Triple; elevation: number }
export type Node = Wall | Opening | Room | FlatObject | Recess;
export type NodeOf<T extends Node["type"]> = Extract<Node, { type: T }>;

/** A flat with every value in it (filled's result). */
export interface Flat {
  name: string; ceiling_height: number; wall_colour: string; trim_colour?: string; notes: string;
  nodes: Node[];
}

type Optional<T, K extends keyof T> = Omit<T, K> & Partial<Pick<T, K>>;
/** A node as it may be written: without the values that filled fills in. */
export type WrittenNode = Wall | Optional<Opening, "sill"> | Optional<Room, "name">
  | Optional<FlatObject, "label" | "rotation" | "elevation" | "built_in"> | Optional<Recess, "elevation">;
export type WrittenFlat = Omit<Flat, "notes" | "nodes"> & { notes?: string; nodes?: WrittenNode[] };

/** A flat as it comes from a file, before mustBeThere has looked at it: anything may be missing or wrong. */
export type Unchecked = { nodes: Record<string, any>[]; [key: string]: any };

/** An object as it stands in the flat (placed's result). */
export type Placed = FlatObject & { on: string[] };

/** A kind of the catalogue. */
export interface Kind { built_in?: boolean; parts?: Part[] }

// ------------------------------------------------------------------ a scene
export type Vertex = [x: number, y: number, z: number];
export type Face = [number, number, number];
export interface Mesh { vertices: Vertex[]; faces: Face[] }

export interface Camera { origin: Vertex; target: Vertex; up: Vertex; fov: number }
/** What part of the flat a thing is that the flat has no object for. */
export type PartName = "floor" | "ceiling" | "wall" | "glass" | "trim";
/** One thing of a scene: what build says of it, and what a look may add (look.ts). */
export interface SceneObject {
  label: string; mesh: Mesh; color: [red: number, green: number, blue: number]; material: string;
  id?: string; on_floor?: true;
  part?: PartName; ceiling?: true; daylight?: true;
  finish?: string; luminous_flux?: number;
}
export interface Scene { document: string; camera: Camera; objects: SceneObject[]; sun_from?: Point; ground?: number }

// ------------------------------------------------------------------ a look
/** A look, as docs/look-format.md says it. Every key may be left out. */
export interface Look {
  start?: Point | null; look_at?: Point | null; sun_from?: Point | null; ground?: number | null;
  surfaces?: Partial<Record<PartName, string>>;
  objects?: Record<string, { finish?: string; luminous_flux?: number }>;
}
