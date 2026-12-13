"""Where things are: in a project folder, or as the installed app (AppImage or Windows)."""
from __future__ import annotations

import json
import os
import sys
from dataclasses import dataclass
from pathlib import Path

REQUIREMENTS = Path(__file__).resolve().parents[1] / "requirements"
WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"


def env_python(env: Path) -> Path:
    return env / ("Scripts/python.exe" if WINDOWS else "bin/python")


def env_colab(env: Path) -> Path:
    return env / ("Scripts/colab.exe" if WINDOWS else "bin/colab")


@dataclass
class Layout:
    data: Path
    temp_root: Path
    local_python: Path
    colab_cli: Path
    library: Path | None
    managed: bool = False  # the app installs its own packages
    config: Path | None = None
    uv: Path | None = None
    fast_python: Path | None = None  # the Fast model's environment

    @classmethod
    def project(cls, root: Path) -> Layout:
        data = root / ".mokuromanager"
        library = root / "manga"
        library.mkdir(exist_ok=True)
        return cls(
            data, root, Path(sys.executable), env_colab(data / "colab-venv"), library,
            fast_python=env_python(data / "fast-venv"),
        )

    @classmethod
    def installed(cls, data: Path, config: Path, default_library: Path, uv: Path) -> Layout:
        layout = cls(
            data, data, env_python(data / "envs/local"), env_colab(data / "envs/colab"), None, True, config, uv,
            env_python(data / "envs/fast"),
        )
        try:
            layout.library = Path(json.loads(config.read_text(encoding="utf-8"))["library"])
        except FileNotFoundError:
            # First launch. From here on the library stays put, even if the app moves.
            try:
                layout.set_library(default_library)
            except OSError:
                pass  # e.g. a read-only folder: the app asks for another one
        except (ValueError, KeyError, TypeError):
            pass  # unreadable config: ask instead of guessing
        return layout

    def library_found(self) -> bool:
        return self.library is not None and self.library.is_dir()

    def set_library(self, folder: Path) -> None:
        folder = folder.absolute()
        folder.mkdir(exist_ok=True)
        if not os.access(folder, os.W_OK):
            raise PermissionError(f"Can't write to {folder}")
        if self.config:
            self.config.parent.mkdir(parents=True, exist_ok=True)
            partial = self.config.with_suffix(".part")
            partial.write_text(json.dumps({"library": str(folder)}, ensure_ascii=False, indent=2), encoding="utf-8")
            partial.replace(self.config)
        self.library = folder
