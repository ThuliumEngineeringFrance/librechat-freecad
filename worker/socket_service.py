"""Run FreeCAD requests from a local Unix socket. No HTTP or download routes."""

import argparse
import json
import os
from pathlib import Path

import socket
import socketserver
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic
from uuid import uuid4

from .parameters import FIELDS, load_request
from .shares import FORMATS, MODEL_ID, publish
from .cad_script import MAX_SOURCE_BYTES, SOURCE_NAME, parse


MAX_MODELS = 32
MAX_MODEL_BYTES = 16 * 1024 * 1024
BUILD_TIMEOUT = 25
MAX_WIRE_BYTES = 32768


def process_request(data, store, build, *, source=None, parent=None):
    with TemporaryDirectory(prefix=".request-", dir=store) as staging:
        root = Path(staging)
        request_file = root / (SOURCE_NAME if source is not None else "request.json")
        try:
            if source is None:
                request_file.write_bytes(data)
                request = load_request(request_file)
            else:
                parse(source)
                request_file.write_bytes(source.encode("utf-8"))
        except ValueError as exc:
            return {"status": "invalid", "message": str(exc)}
        if sum(1 for path in store.iterdir() if path.name.startswith("model-")) >= MAX_MODELS:
            return {"status": "unavailable", "message": "Quota local atteint ; contacter l’administrateur."}

        output = root / "exports"
        try:
            build(request_file, output)
            sizes = [output.joinpath(name).stat().st_size for name in FORMATS.values()]
            if not all(sizes) or sum(sizes) > MAX_MODEL_BYTES:
                return {"status": "failed", "message": "Taille des exports invalide ou supérieure au quota."}
            model_id = f"model-{uuid4().hex}"
            if source is not None:
                (output / SOURCE_NAME).write_bytes(source.encode("utf-8"))
                (output / "revision.json").write_text(json.dumps({"parent_model_id": parent}), encoding="utf-8")
            output.rename(store / model_id)
        except subprocess.TimeoutExpired:
            return {"status": "failed", "message": "Délai de génération FreeCAD dépassé."}
        except (OSError, subprocess.CalledProcessError) as exc:
            print(f"FreeCAD: {type(exc).__name__}", file=sys.stderr)
            return {"status": "failed", "message": "FreeCAD n’a pas pu générer ou vérifier les exports."}

    if source is not None:
        return {"status": "generated", "model_id": model_id, "parent_model_id": parent,
                "units": "mm", "script_available": True, "available_formats": [*FORMATS, "python"],
                "downloads_available": False}
    return {
        "status": "generated",
        "model_id": model_id,
        "shape": request.shape,
        "units": "mm",
        "parameters": dict(zip(FIELDS[request.shape], request.dimensions_mm)),
        "available_formats": list(FORMATS),
        "downloads_available": False,
    }


def run_worker(request_file, output):
    flag = "--script" if request_file.name == SOURCE_NAME else "--request"
    subprocess.run(
        [sys.executable, "-m", "worker", str(output), flag, str(request_file)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "HOME", "LANG")
             if key in os.environ},
        timeout=BUILD_TIMEOUT, check=True,
    )


def read_script(store, model_id):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        return {"status": "invalid", "message": "Identifiant de modèle invalide."}
    model = store / model_id
    source = model / SOURCE_NAME
    if model.is_symlink() or source.is_symlink() or not source.is_file():
        return {"status": "unavailable", "message": "Ce modèle n’a pas de script enregistré."}
    with source.open("rb") as file:
        data = file.read(MAX_SOURCE_BYTES + 1)
    if len(data) > MAX_SOURCE_BYTES:
        return {"status": "unavailable", "message": "Script enregistré trop grand."}
    return {"status": "ready", "model_id": model_id, "source": data.decode("utf-8")}


def dispatch(data, server):
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError):
        return {"status": "invalid", "message": "Demande JSON invalide."}
    if isinstance(payload, str):
        return publish(server.store, server.share_dir, server.ttl, payload)
    if isinstance(payload, dict) and "operation" in payload:
        operation = payload["operation"]
        if operation == "read_script" and payload.keys() == {"operation", "model_id"}:
            return read_script(server.store, payload["model_id"])
        if (operation == "build_script" and payload.keys() == {"operation", "source", "parent_model_id"}
                and isinstance(payload["source"], str)):
            parent = payload["parent_model_id"]
            if parent is not None:
                previous = read_script(server.store, parent)
                if previous["status"] != "ready":
                    return previous
            return process_request(data, server.store, server.build, source=payload["source"], parent=parent)
        return {"status": "invalid", "message": "Opération de script invalide."}
    return process_request(data, server.store, server.build)


class RequestHandler(socketserver.BaseRequestHandler):
    def read_request(self):
        deadline = monotonic() + 2
        line = bytearray()
        while len(line) <= MAX_WIRE_BYTES and b"\n" not in line:
            remaining = deadline - monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.request.settimeout(remaining)
            chunk = self.request.recv(min(1024, MAX_WIRE_BYTES + 2 - len(line)))
            if not chunk:
                break
            line.extend(chunk)
        return line

    def handle(self):
        try:
            line = self.read_request()
            if not line.endswith(b"\n") or len(line) > MAX_WIRE_BYTES + 1:
                result = {"status": "invalid", "message": "Demande JSON trop longue ou incomplète."}
            else:
                try:
                    result = dispatch(line[:-1], self.server)
                except OSError:
                    result = {"status": "failed", "message": "Stockage FreeCAD indisponible."}
            self.request.settimeout(2)
            self.request.sendall(json.dumps(result, ensure_ascii=False).encode("utf-8") + b"\n")
        except (TimeoutError, BrokenPipeError, ConnectionResetError):
            return


class WorkerServer(getattr(socketserver, "UnixStreamServer", socketserver.BaseServer)):
    request_queue_size = 2

    def __init__(self, socket_path, store, build=run_worker, listener=None, share_dir=None, ttl=10):
        if not hasattr(socketserver, "UnixStreamServer"):
            raise NotImplementedError("Les sockets Unix sont nécessaires")
        self.store = store
        self.build = build
        self.share_dir = share_dir
        self.ttl = ttl
        super().__init__(str(socket_path), RequestHandler, bind_and_activate=listener is None)
        if listener is not None:
            self.socket.close()
            self.socket = listener


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("socket", type=Path, help="Socket absent, dans un dossier dédié")
    parser.add_argument("store", type=Path, help="Dossier privé de stockage des pièces")
    parser.add_argument("--systemd", action="store_true", help="Utiliser le socket fourni par systemd")
    parser.add_argument("--share-dir", type=Path, help="Dossier public réservé aux copies temporaires")
    parser.add_argument("--share-ttl", type=int, default=10, choices=range(1, 61), metavar="MINUTES")
    args = parser.parse_args()
    if args.share_dir is not None:
        private, public = args.store.resolve(), args.share_dir.resolve()
        if (args.share_dir.is_symlink() or not public.is_dir()
                or private.is_relative_to(public) or public.is_relative_to(private)):
            parser.error("Les dossiers de stockage privé et de partage doivent être distincts et non imbriqués")
    share_options = {"share_dir": args.share_dir, "ttl": args.share_ttl}
    if not args.systemd and (args.socket.exists() or args.socket.is_symlink()):
        parser.error("Le chemin du socket existe déjà")
    os.umask(0o077)
    args.store.mkdir(mode=0o700, parents=True, exist_ok=True)
    if args.store.is_symlink() or args.store.stat().st_mode & 0o077:
        parser.error("Le dossier de stockage doit être privé (0700), sans lien symbolique")
    # Staging directories left by an interrupted run hold no completed model.
    # Do not clean them here: another service could still be using the same store.
    if args.systemd:
        if os.getenv("LISTEN_PID") != str(os.getpid()) or os.getenv("LISTEN_FDS") != "1":
            parser.error("Un seul socket d’activation systemd est attendu")
        with socket.socket(fileno=3) as listener:
            if (listener.family != socket.AF_UNIX or listener.getsockname() != str(args.socket)
                    or not listener.getsockopt(socket.SOL_SOCKET, socket.SO_ACCEPTCONN)):
                parser.error("Socket d’activation inattendu")
            with WorkerServer(args.socket, args.store, listener=listener, **share_options) as server:
                server.serve_forever()
        return

    with WorkerServer(args.socket, args.store, **share_options) as server:
        try:
            args.socket.chmod(0o660)
            server.serve_forever()
        finally:
            args.socket.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
