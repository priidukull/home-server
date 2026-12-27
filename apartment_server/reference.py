"""Writes docs/tools.md, the reference of the connector's tools, from the server's own tool list.

    pixi run python -m apartment_server.reference      # after a tool or its description changed

What an AI model is told about a tool and what the reference says are thus one text;
tests/test_apartment_server.py fails when the file is not what this writes.
"""

import asyncio
import os

from . import server

PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "tools.md")

INTRO = """# The connector's tools

<!-- Written by `pixi run python -m apartment_server.reference` from the server's tool list. Don't edit: change the tool in apartment_server/server.py and run it again. -->

The edit link (`/e/<edit secret>/mcp`) is an MCP server over streamable HTTP. An AI model
that connects to it is given the instructions and the tools below, word for word. The
flat's data and what is refused or warned about are in [flat-format.md](flat-format.md).

## What the AI model is told on connecting

{instructions}

## How the tools are named

`get_` reads. `add_`, `change_` and `remove_` edit a node of the type named (`object`,
`wall`, `opening`, `room`), and `change_flat` the values of the flat itself. One exception
is deliberate: an object has `move_object` beside `change_object`, because moving
furniture is what the tools are mostly used for. `move_object` changes where an object
stands and what it is attached to; `change_object` everything else about it.

## What a tool answers

- **An edit that was made** answers with `done` (what was done, in words), `view` (the
  view link), `warnings` (a list of texts, empty when nothing looks wrong) and the changed
  node under its type: `object`, `wall`, `opening` or `room`. A removal answers
  with `removed` instead: the list of the nodes taken out, the named one first and then
  everything under it, so that they can be added again. `change_flat` answers with the
  flat's `ceiling_height` and `wall_colour`. An edit of an object lists that object's
  warnings; an edit of structure lists the whole flat's.
- **An edit that is refused** answers as an MCP tool error (`isError`) whose text is the
  reason. The flat, its file and its scene are then as they were.
- `get_layout` answers with the whole flat, and `get_plan` with a PNG image.

## The tools
"""


def _type(schema):
    """A JSON schema's type in a few words."""
    if "anyOf" in schema:
        return " or ".join(t for t in dict.fromkeys(_type(s) for s in schema["anyOf"]) if t != "null")
    if schema.get("type") == "array":
        return "list of " + _type(schema.get("items", {}))
    return {"number": "number", "integer": "whole number", "string": "text", "boolean": "true or false",
            "object": "object", "null": "null"}.get(schema.get("type"), "any")


def tools_markdown():
    mcp = server.make_mcp(None, {"view": ""}, public=False)  # no tool is called, so no flat is needed
    out = [INTRO.format(instructions=mcp.instructions)]
    for tool in asyncio.run(mcp.list_tools()):
        out.append(f"### `{tool.name}`\n\n{' '.join(tool.description.split())}\n")
        inputs, required = tool.inputSchema.get("properties", {}), tool.inputSchema.get("required", [])
        if not inputs:
            out.append("No inputs.\n")
            continue
        out.append("| Input | Type | |\n|---|---|---|")
        for name, schema in inputs.items():
            need = "required" if name in required else (
                f"default {schema['default']}" if schema.get("default") is not None else "optional")
            out.append(f"| `{name}` | {_type(schema)} | {need} |")
        out.append("")
    return "\n".join(out)


if __name__ == "__main__":
    os.makedirs(os.path.dirname(PATH), exist_ok=True)
    with open(PATH, "w", encoding="utf-8") as f:
        f.write(tools_markdown())
    print(f"Wrote {PATH}")
