"""One flat on disk: the data folder that holds it, and the one way to change it.

The folder holds state.json (the flat as it is now, as it was authored, and the two links'
secrets), model.FCStd and scene/, the scene folder the page shows. Every change rebuilds
the last two, and a change whose model can't be built is not made.
"""

import json
import os
import secrets

from . import fcbuild, layout


def _write_json(path: str, data: dict) -> None:
    tmp = path + ".new"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
    os.replace(tmp, path)


class Store:
    """The flat as it is now and as it was authored, its FreeCAD file and its scene folder; all on disk."""

    def __init__(self, folder: str, source: str) -> None:
        os.makedirs(folder, exist_ok=True)
        self.fcstd = os.path.join(folder, "model.FCStd")
        self.scene = os.path.join(folder, "scene")
        self._state_path = os.path.join(folder, "state.json")
        if os.path.exists(self._state_path):
            with open(self._state_path, encoding="utf-8") as f:
                self.state = json.load(f)
            self.state["current"] = layout.check(self.state["current"])
        else:
            with open(source, encoding="utf-8") as f:
                authored = json.load(f)
            self.state = {"authored": authored, "current": layout.check(authored),
                          "edit_token": secrets.token_urlsafe(24), "view_token": secrets.token_urlsafe(24)}
            _write_json(self._state_path, self.state)
        self.edit_token, self.view_token = self.state["edit_token"], self.state["view_token"]
        fcbuild.build(self.current, self.fcstd, self.scene)

    @property
    def current(self) -> layout.Flat:
        return self.state["current"]

    def apply(self, apartment: layout.Flat) -> None:
        """Make `apartment` the current flat. If its model can't be built, nothing changes."""
        try:
            fcbuild.build(apartment, self.fcstd, self.scene)
        except RuntimeError as e:
            raise layout.LayoutError(f"the model could not be built with this change ({e}); nothing was changed")
        self.state["current"] = apartment
        _write_json(self._state_path, self.state)

    def reset(self) -> None:
        """Back to the flat as it was authored, whatever was changed since."""
        self.apply(layout.check(self.state["authored"]))
