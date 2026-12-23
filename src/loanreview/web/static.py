"""Serve built workbench assets with an explicit SPA route allowlist."""

from pathlib import Path

from fastapi import FastAPI
from starlette.responses import FileResponse
from starlette.staticfiles import StaticFiles


def mount_workbench(app: FastAPI, directory: Path) -> None:
    directory = directory.resolve()
    if not (directory / "index.html").is_file():
        return
    assets = directory / "assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets, follow_symlink=False), name="workbench-assets")

    @app.get("/", include_in_schema=False)
    @app.get("/runs/{run_id}", include_in_schema=False)
    @app.get("/runs/{run_id}/replay", include_in_schema=False)
    @app.get("/evaluations", include_in_schema=False)
    def workbench():
        return FileResponse(directory / "index.html", headers={"Cache-Control": "no-store"})
