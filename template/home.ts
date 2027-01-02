/* The home template's own data, made into a scene for its page.

The template (template/build.ts) is one file that holds a flat and a look as JSON text, and
builds their scene itself when it opens. sceneOf(flatText, lookText) is that step: it fills in
what the flat leaves out, builds the shapes and puts the look on them.

What is checked is only what would otherwise fail without saying why (layout.mustBeThere): the
data is written by an AI model, and the person who opens the file can do no more than pass a
message on.
*/

import * as layout from "../src/layout.ts";
import * as shapes from "../src/scene.ts";
import * as looks from "../src/look.ts";
import type { Scene } from "../src/types.ts";

/** The file holds nothing yet: its message is for the person, as it is. */
export class NoHome extends Error {
  name = "NoHome";
}

/** The scene of the flat and the look in the file's two blocks, given as their text. Throws
NoHome if the flat has no node, and an Error with the reason if the data can't be shown. */
export function sceneOf(flatText: string, lookText: string): Scene {
  const flat = JSON.parse(flatText);
  if (!(flat.nodes ?? []).length) throw new NoHome("There is nothing in this file yet. Give the file to an AI chat assistant: "
    + "it will ask about your home, or one room of it, and build it here.");
  layout.mustBeThere(flat);
  return looks.dressed(shapes.build(layout.filled(flat)), JSON.parse(lookText));
}
