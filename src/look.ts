/* How a flat looks beyond its shapes and colours (docs/look-format.md).

A flat says what is where. A look says what the page needs besides: which finish a thing has,
whether it is a lamp, where the walk starts, where the sun stands and how far the ground outside
lies below the floor. dressed(scene, look) puts a look on the scene that scene.ts's build made of
the flat; the page (template/page.html) shows the result.

A look is in the flat's units (millimetres), a scene in metres. A point or a length that is not
one is refused with the reason, and so is a lamp's light that is no number and a value given as
null; a finish is not looked at, and the page shows one it does not know as plain paint.
*/

import * as shapes from "./scene.ts";
import type { Look, Point, Scene, SceneObject } from "./types.ts";

const OF_A_THING = ["finish", "luminousFlux"] as const; // what a look may say of an object

// An Error if a value is given as null: what a look does not say is left out. `of` names whose values they are.
function noNull(values: object, of: string): void {
  for (const [key, v] of Object.entries(values)) if (v === null) throw new Error(`${of} ${key} is null: leave it out, or give it a value`);
}

// The look's value of that name if it is [x, y], undefined if it is left out; else an Error.
function pair(look: Look, name: "start" | "lookAt" | "sunFrom"): Point | undefined {
  const v = look[name];
  if (v === undefined) return undefined;
  if (!Array.isArray(v) || v.length !== 2 || !v.every(Number.isFinite)) throw new Error(`the look's ${name} must be [x, y], two numbers, and is ${JSON.stringify(v)}`);
  return v;
}

/** The scene with the look on it: a new scene; neither is changed. An object of the flat is
found by its node's id, a floor, wall or pane by what part of the flat it is. Throws an Error
with the reason if a point, the sun's side, the ground or a lamp's light is not what it must be,
or if any value is given as null. */
export function dressed(scene: Scene, look: Look): Scene {
  if (typeof look !== "object" || look === null || Array.isArray(look)) throw new Error("the look must be a JSON object");
  noNull(look, "the look's");
  noNull(look.surfaces ?? {}, "the look's surface");
  noNull(look.objects ?? {}, "the look's object");
  for (const [id, said] of Object.entries(look.objects ?? {})) noNull(said, `the look's object ${id}'s`);
  const start = pair(look, "start"), lookAt = pair(look, "lookAt"), sun = pair(look, "sunFrom");
  if ((start === undefined) !== (lookAt === undefined)) throw new Error("the look has one of start and lookAt, and needs both or neither");
  if (sun && !sun[0] && !sun[1]) throw new Error("the look's sunFrom is [0, 0], which is no direction");
  if (look.ground !== undefined && !Number.isFinite(look.ground)) throw new Error(`the look's ground must be a number, and is ${JSON.stringify(look.ground)}`);
  const objects = scene.objects.map((thing): SceneObject => {
    if (thing.id !== undefined) {
      const said = look.objects?.[thing.id] ?? {}, flux = said.luminousFlux;
      if (flux !== undefined && !(Number.isFinite(flux) && flux >= 0)) {
        throw new Error(`the look's luminousFlux of ${thing.id} must be a number of lumens, not below zero, and is ${JSON.stringify(flux)}`);
      }
      return { ...thing, ...Object.fromEntries(OF_A_THING.filter((key) => said[key] !== undefined).map((key) => [key, said[key]])) };
    }
    const finish = look.surfaces?.[thing.part!];
    return finish === undefined ? thing : { ...thing, finish };
  });
  const out = { ...scene, objects };
  if (start && lookAt) {
    const ahead: Point = [lookAt[0] - start[0], lookAt[1] - start[1]];
    out.camera = shapes.cameraAt(start, ahead[0] || ahead[1] ? ahead : [0, 1]);   // looking at where it stands: north
  }
  if (sun) out.sunFrom = sun;
  if (look.ground !== undefined) out.ground = look.ground / 1000;
  return out;
}
