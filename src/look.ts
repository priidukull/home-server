/* How a flat looks beyond its shapes and colours (docs/look-format.md).

A flat says what is where. A look says what the page needs besides: which finish a thing has,
whether it is a lamp, where the walk starts, where the sun stands and how far the ground outside
lies below the floor. dressed(scene, look) puts a look on the scene that scene.ts's build made of
the flat; the page (template/page.html) shows the result.

A look is in the flat's units (millimetres), a scene in metres. A point or a length that is not
one is refused with the reason; a finish is not looked at, and the page shows one it does not know
as plain paint.
*/

import * as shapes from "./scene.ts";
import type { Look, Point, Scene, SceneObject } from "./types.ts";

const OF_A_THING = ["finish", "luminous_flux"] as const; // what a look may say of an object

// The look's value of that name if it is [x, y], undefined if it is left out (or null); else an Error.
function pair(look: Look, name: "start" | "look_at" | "sun_from"): Point | undefined {
  const v = look[name];
  if (v === undefined || v === null) return undefined;
  if (!Array.isArray(v) || v.length !== 2 || !v.every(Number.isFinite)) throw new Error(`the look's ${name} must be [x, y], two numbers, and is ${JSON.stringify(v)}`);
  return v;
}

/** The scene with the look on it: a new scene; neither is changed. An object of the flat is
found by its node's id, a floor, wall or pane by what part of the flat it is. Throws an Error
with the reason if a point, the sun's side or the ground is not what it must be. */
export function dressed(scene: Scene, look: Look): Scene {
  const start = pair(look, "start"), lookAt = pair(look, "look_at"), sun = pair(look, "sun_from");
  if ((start === undefined) !== (lookAt === undefined)) throw new Error("the look has one of start and look_at, and needs both or neither");
  if (sun && !sun[0] && !sun[1]) throw new Error("the look's sun_from is [0, 0], which is no direction");
  if (look.ground != null && !Number.isFinite(look.ground)) throw new Error(`the look's ground must be a number, and is ${JSON.stringify(look.ground)}`);
  const objects = scene.objects.map((thing): SceneObject => {
    if (thing.id !== undefined) {
      const said = look.objects?.[thing.id] ?? {};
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
  if (sun) out.sun_from = sun;
  if (look.ground != null) out.ground = look.ground / 1000;
  return out;
}
