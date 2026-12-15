"""Temporary copies for the opt-in static download directory (not authentication)."""

import argparse
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
from tempfile import TemporaryDirectory
from time import time

from .cad_script import SOURCE_NAME


FORMATS = {"stl": "model.stl", "step": "model.step", "fcstd": "model.FCStd"}
URL_PREFIX = "librechat-freecad-shares"
MODEL_ID = re.compile(r"model-[0-9a-f]{32}")
TOKEN = re.compile(r"[0-9a-f]{48}")
MAX_SHARES = 32


def prune(root, *, now=None):
    now = time() if now is None else now
    for entry in root.iterdir():
        if not TOKEN.fullmatch(entry.name):
            continue
        try:
            info = entry.lstat()
            if stat.S_ISDIR(info.st_mode) and info.st_mtime <= now:
                shutil.rmtree(entry)
        except FileNotFoundError:
            continue


def publish(store, root, ttl_minutes, model_id, *, clock=time):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        return {"status": "invalid", "message": "Identifiant de modèle invalide."}
    if root is None:
        return {"status": "unavailable", "message": "Le partage temporaire n’est pas activé."}
    model = store / model_id
    if model.is_symlink() or not model.is_dir() or not all(
        (model / name).is_file() and not (model / name).is_symlink() for name in FORMATS.values()
    ):
        return {"status": "unavailable", "message": "Modèle introuvable ou exports incomplets."}

    files = dict(FORMATS)
    source = model / SOURCE_NAME
    if source.is_file() and not source.is_symlink():
        files["python"] = SOURCE_NAME

    return publish_files(root, ttl_minutes, model_id, {fmt: model / name for fmt, name in files.items()}, clock=clock)


def publish_files(root, ttl_minutes, model_id, files, *, clock=time, live=False):
    prune(root, now=clock())
    if sum(TOKEN.fullmatch(p.name) is not None for p in root.iterdir()) >= MAX_SHARES:
        return {"status": "unavailable", "message": "Trop de partages actifs. Réessayer après expiration."}

    token = secrets.token_hex(24)
    with TemporaryDirectory(prefix=".incoming-", dir=root) as tmp:
        # The outer staging directory remains 0700 until the bundle is renamed into place.
        staging = Path(tmp) / "bundle"
        staging.mkdir()
        # Only mutate the nested directory: the token directory mtime is the expiry.
        destination = staging
        if live:
            destination = staging / 'live'
            destination.mkdir()
            destination.chmod(0o755)
        for source in files.values():
            target = destination / source.name
            shutil.copyfile(source, target)
            target.chmod(0o644)
        staging.chmod(0o755)
        expires = int(clock()) + ttl_minutes * 60
        # Published directories are immutable; mtime stores their deadline for the timer.
        os.utime(staging, (expires, expires))
        staging.rename(root / token)
    return {
        "status": "shared", "model_id": model_id,
        "expires_at": datetime.fromtimestamp(expires, timezone.utc).isoformat(),
        "expires_in_minutes": ttl_minutes,
        "downloads": {
            fmt: {"filename": source.name, "url": f"{URL_PREFIX}/{token}/{'live/' if live else ''}{source.name}"}
            for fmt, source in files.items()
        },
    }


def main():
    parser = argparse.ArgumentParser(description="Supprimer les partages FreeCAD expirés.")
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    if args.root.is_symlink() or not args.root.is_dir():
        parser.error("Le dossier de partage doit être un dossier réel.")
    prune(args.root)


if __name__ == "__main__":
    main()
