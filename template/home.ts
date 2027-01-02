/* The home template's own data, made into a scene for its page.

The template (template/build.ts) is one file that holds a flat and a look as JSON text, and
builds their scene itself when it opens. read(flatText, lookText) is that step: it checks the
flat and fills in what it leaves out, builds the shapes and puts the look on them.

The data is written by an AI model, and the person who opens the file can do no more than pass a
message on: what can't be built is refused in words to pass on (layout.check), and what only
looks wrong is listed beside the scene (layout.warnings).
*/

import * as layout from "../src/layout.ts";
import * as shapes from "../src/scene.ts";
import * as looks from "../src/look.ts";
import type { Scene } from "../src/types.ts";

/** The file holds nothing yet: its message is for the person, as it is. */
export class NoHome extends Error {
  name = "NoHome";
}

/** The scene of the flat and the look in the file's two blocks, given as their text, and what
looks wrong with the flat. Throws NoHome if the flat is sound and has no node, as the template
comes, and an Error with the reason if the data can't be shown. */
export function read(flatText: string, lookText: string): { scene: Scene; warnings: string[] } {
  const flat = layout.check(JSON.parse(flatText)); // first: a flat that is broken is no empty one
  if (!flat.nodes.length) throw new NoHome("There is nothing in this file yet. Give the file to an AI chat assistant: "
    + "it will ask about your home, or one room of it, and build it here.");
  return { scene: looks.dressed(shapes.build(flat), JSON.parse(lookText)), warnings: layout.warnings(flat) };
}
