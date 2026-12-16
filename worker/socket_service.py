"""Run FreeCAD requests from a local Unix socket. No HTTP or download routes."""

import argparse
from base64 import b64encode
import json
import os
from pathlib import Path

import socket
import socketserver
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, time
from uuid import uuid4


from .drawing import DIMENSIONS, FRAMES
from .parameters import FIELDS, load_request
from .shares import FORMATS, MODEL_ID, TOKEN, URL_PREFIX, publish, publish_files
from .preview_renderer import PNG, VIEWS
from .cad_script import SOURCE_NAME, ParseError, parse
from .errors import BuildError
from .sandbox_service import MAX_PREVIEW_BYTES, MAX_PYTHON_BYTES, PREVIEW_PREFIX, unpack_exports
from .sandbox_runner import HEADER


MAX_MODELS = 32
MAX_MODEL_BYTES = 16 * 1024 * 1024
BUILD_TIMEOUT = 25
MAX_WIRE_BYTES = 32768
MAX_VIEW_STL_BYTES = 512 * 1024


def process_request(data, store, build, *, source=None, parent=None, language="cad"):
    with TemporaryDirectory(prefix=".request-", dir=store) as staging:
        root = Path(staging)
        request_file = root / (SOURCE_NAME if source is not None else "request.json")
        try:
            if source is None:
                request_file.write_bytes(data)
                request = load_request(request_file)
            else:
                encoded = source.encode("utf-8")
                if language == "python":
                    if not source.strip() or len(encoded) > MAX_PYTHON_BYTES or b"\x00" in encoded:
                        raise ValueError("Source Python vide, invalide ou supérieure à 5 000 octets.")
                else:
                    parse(source)
                request_file.write_bytes(encoded)
        except ParseError as exc:
            result = dict(status="invalid", code="CAD_SCRIPT", stage="parse", message=str(exc),
                          hint="Corriger le script CAO avant de relancer la génération.")
            if exc.line:
                result["line"] = exc.line
            return result
        except ValueError as exc:
            return {"status": "invalid", "message": str(exc)}
        if sum(1 for path in store.iterdir() if path.name.startswith("model-")) >= MAX_MODELS:
            return {"status": "unavailable", "message": "Quota local atteint ; contacter l’administrateur."}

        output = root / "exports"
        try:
            build(request_file, output)
            sizes = [output.joinpath(name).stat().st_size for name in FORMATS.values()]
            if not all(sizes) or sum(sizes) > MAX_MODEL_BYTES:
                return BuildError("SIZE").details
            model_id = f"model-{uuid4().hex}"
            if source is not None:
                (output / SOURCE_NAME).write_bytes(source.encode("utf-8"))
                (output / "revision.json").write_text(
                    json.dumps({"parent_model_id": parent, "language": language}), encoding="utf-8")
            output.rename(store / model_id)
        except BuildError as exc:
            return exc.details
        except subprocess.TimeoutExpired:
            return BuildError("TIMEOUT").details
        except subprocess.CalledProcessError as exc:
            print(f"FreeCAD: exit {exc.returncode}", file=sys.stderr)
            return BuildError("WORKER").details
        except OSError as exc:
            print(f"FreeCAD: {type(exc).__name__}", file=sys.stderr)
            return BuildError("STORAGE").details

    if source is not None:
        return {"status": "generated", "model_id": model_id, "parent_model_id": parent,
                "units": "mm", "script_available": True, "language": language,
                "available_formats": [*FORMATS, "python"],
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
    diagnostic = output.parent / "diagnostic.json"
    process = subprocess.run(
        [sys.executable, "-m", "worker", str(output), flag, str(request_file),
         "--diagnostic", str(diagnostic)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        env={key: os.environ[key] for key in ("PATH", "LD_LIBRARY_PATH", "PYTHONPATH", "HOME", "LANG")
             if key in os.environ},
        timeout=BUILD_TIMEOUT, check=False,
    )
    if process.returncode and diagnostic.is_file():
        try:
            info = json.loads(diagnostic.read_text(encoding="utf-8"))
            raise BuildError(info["code"], info.get("line"), info.get("operation"))
        except (KeyError, TypeError, json.JSONDecodeError):
            pass
    process.check_returncode()


def sandbox_exchange(endpoint, payload, limit):
    deadline = monotonic() + BUILD_TIMEOUT
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.settimeout(BUILD_TIMEOUT)
            client.connect(str(endpoint))
            client.sendall(payload)
            client.shutdown(socket.SHUT_WR)
            data = bytearray()
            while len(data) <= limit:
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise TimeoutError
                client.settimeout(remaining)
                chunk = client.recv(min(65536, limit + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
    except TimeoutError as exc:
        raise subprocess.TimeoutExpired("FreeCAD isolé", BUILD_TIMEOUT) from exc
    if len(data) > limit:
        raise OSError("Réponse du service isolé trop grande")
    return data


def run_isolated(endpoint, request_file, output):
    source = request_file.read_bytes()
    try:
        data = sandbox_exchange(endpoint, source, MAX_MODEL_BYTES + HEADER.size)
        exports = list(unpack_exports(data))
    except BuildError:
        raise
    except OSError as exc:
        raise BuildError("SANDBOX") from exc
    except ValueError as exc:
        raise BuildError("PROTOCOL") from exc
    output.mkdir()
    for name, contents in exports:
        (output / name).write_bytes(contents)


def view_mesh(store, model_id):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        return {"status": "invalid", "message": "Identifiant de modèle invalide."}
    model = store / model_id
    mesh = model / FORMATS["stl"]
    if model.is_symlink() or mesh.is_symlink() or not mesh.is_file():
        return {"status": "unavailable", "message": "Le STL de ce modèle n’est pas disponible."}
    with mesh.open("rb") as file:
        data = file.read(MAX_VIEW_STL_BYTES + 1)
    if not 0 < len(data) <= MAX_VIEW_STL_BYTES:
        return {"status": "unavailable", "message": "STL vide ou trop volumineux pour le visualiseur (512 Kio maximum)."}
    return {"status": "ready", "model_id": model_id, "stl_base64": b64encode(data).decode("ascii")}


def share_viewer(server, model_id):
    if server.share_dir is None:
        return {"status": "unavailable", "message": "Le partage temporaire n’est pas activé."}
    mesh = view_mesh(server.store, model_id)
    if mesh["status"] != "ready":
        return mesh
    template = Path(__file__).resolve().parents[1] / "plugin/librechat-freecad/server/model-viewer.html"
    html, sep, body = template.read_text(encoding="utf-8").partition("<script>")
    script, end, footer = body.partition("</script>")
    if not sep or not end:
        return {"status": "unavailable", "message": "Modèle HTML du visualiseur incompatible."}
    html = html.replace('<html lang="fr">', '<html lang="fr" class="live">')
    with TemporaryDirectory(prefix=".viewer-", dir=server.store) as tmp:
        page = Path(tmp) / "viewer.html"
        js = Path(tmp) / "viewer.js"
        page.write_text(html + '<script src="./viewer.js"></script>' + footer, encoding="utf-8")
        renderer = template.with_name('cad.min.js').read_text(encoding='utf-8')
        js.write_text(script.replace('/* CAD_RENDERER */', renderer), encoding="utf-8")
        write_frame(Path(tmp), mesh, 1, server.store / model_id)
        files = {path.name: path for path in Path(tmp).iterdir()}
        result = publish_files(server.share_dir, 60, model_id, files, live=True)
    if result["status"] == "shared":
        url = result.pop("downloads")["viewer.html"]["url"]
        result["viewer_url"] = url
        token = Path(url).parts[-3]
        (server.store / model_id / '.viewer').write_text(token, encoding='ascii')
    return result


def drawing_allowed(model):
    # Never open script-produced FCStd files outside the isolated Python service.
    source = model / SOURCE_NAME
    original = model / FORMATS['fcstd']
    return (not model.is_symlink() and not source.exists() and not source.is_symlink()
            and not (model / 'revision.json').exists() and not original.is_symlink() and original.is_file())


def run_drawing(model, output, revision, changes=None):
    args = [sys.executable, '-m', 'worker.drawing', str(model / FORMATS['fcstd']), str(output), str(revision)]
    if changes:
        args.append(json.dumps(changes))
    subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   timeout=10 if changes else 4, check=True)


def publish_drawings(folder, model, revision, prepared=None):
    if not drawing_allowed(model):
        return []
    published = []
    try:
        with TemporaryDirectory(prefix='.sheet-', dir=model) as tmp:
            if prepared is None:
                prepared = Path(tmp)
                run_drawing(model, prepared, revision)
            for size in ('A4', 'A3'):
                for ext in ('svg', 'pdf'):
                    name = f'{size}.{ext}'
                    path = prepared / name
                    if not path.is_file() or not 0 < path.stat().st_size <= 1024 * 1024:
                        continue
                    target = folder / f'plan-{revision}-{name}'
                    staging = target.with_suffix('.tmp')
                    staging.write_bytes(path.read_bytes())
                    staging.chmod(0o644)
                    staging.replace(target)
                    published.append(name)
    except (OSError, subprocess.SubprocessError) as exc:
        print(f'FreeCAD drawing: {type(exc).__name__}', file=sys.stderr)
    return published


def write_frame(folder, mesh, revision, model, prepared=None):
    # Publish data before the pointer. A reader never sees a partially written mesh.
    name = f'mesh-{revision}.txt'
    manifest = {'revision': revision, 'drawings': publish_drawings(folder, model, revision, prepared)}
    if prepared and not manifest['drawings']:
        raise OSError('Aucune feuille publiée')
    for filename, data in [(name, mesh['stl_base64']), ('manifest.json', json.dumps(manifest))]:
        tmp = folder / (filename + '.tmp')
        tmp.write_text(data, encoding='ascii')
        tmp.chmod(0o644)
        tmp.replace(folder / filename)
    if revision > 1:
        (folder / f'mesh-{revision-1}.txt').unlink(missing_ok=True)
        for old in folder.glob(f'plan-{revision-1}-*'):
            old.unlink(missing_ok=True)


def active_viewer(server, model):
    binding = model / '.viewer'
    if server.share_dir is None or binding.is_symlink() or not binding.is_file():
        return None
    token = binding.read_text(encoding='ascii')
    if not TOKEN.fullmatch(token):
        return None
    session = server.share_dir / token
    folder = session / 'live'
    if (session.is_symlink() or not session.is_dir() or session.stat().st_mtime <= time()
            or folder.is_symlink() or not folder.is_dir()):
        return None
    return folder


def preview_drawing(server, payload):
    model_id, size = payload['model_id'], payload['size']
    add, remove = payload['add'], payload['remove']
    if (not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id)
            or not isinstance(size, str) or size not in FRAMES or type(payload['reset']) is not bool
            or any(not isinstance(items, list) or len(items) > len(DIMENSIONS)
                   or any(not isinstance(item, str) or item not in DIMENSIONS for item in items)
                   for items in (add, remove)) or set(add).intersection(remove)):
        return {'status': 'invalid', 'message': 'Format, identifiant ou sélection de cotes invalide.'}
    model = server.store / model_id
    if not drawing_allowed(model):
        return {'status': 'unavailable', 'message': 'Plan réservé aux modèles paramétriques de generate_model.'}
    state = model / '.drawing.json'
    changes = {key: payload[key] for key in ('size', 'add', 'remove', 'reset')}
    try:
        live = active_viewer(server, model)
        revision = json.loads((live / 'manifest.json').read_text())['revision'] if live else 1
        edit = bool(add or remove or changes['reset'])
        if live and edit:
            revision += 1
        with TemporaryDirectory(prefix='.preview-plan-', dir=model) as tmp:
            output = Path(tmp)
            run_drawing(model, output, revision, changes)
            if (output / 'error.txt').exists():
                return {'status': 'invalid', 'message': (output / 'error.txt').read_text(encoding='utf-8')}
            options = json.loads((output / 'options.json').read_text())
            with (output / 'drawing.png').open('rb') as stream:
                image = stream.read(MAX_PREVIEW_BYTES + 1)
            if len(image) > MAX_PREVIEW_BYTES or not image.startswith(PNG):
                raise ValueError('PNG invalide')
            if edit:
                (output / 'options.json').replace(state)
            result = {'status': 'ready', 'model_id': model_id, 'size': size, **options,
                      'png_base64': b64encode(image).decode('ascii')}
            if live and edit:
                try:
                    mesh = view_mesh(server.store, model_id)
                    if mesh['status'] != 'ready':
                        raise OSError('STL indisponible')
                    write_frame(live, mesh, revision, model, output)
                    result['viewer_updated'] = True
                except OSError:
                    result['viewer_error'] = 'Cotes enregistrées, mais la vue en ligne n’a pas été actualisée.'
            return result
    except (OSError, ValueError, subprocess.SubprocessError):
        return {'status': 'failed', 'message': 'Plan PNG indisponible. Vérifier TechDraw, le cartouche et CairoSVG.'}


def sync_viewer(server, parent, result):
    if not parent or server.share_dir is None or result['status'] != 'generated':
        return result
    binding = server.store / parent / '.viewer'
    try:
        folder = active_viewer(server, server.store / parent)
        if folder is None:
            return result
        token = folder.parent.name
        manifest = json.loads((folder / 'manifest.json').read_text(encoding='ascii'))
        mesh = view_mesh(server.store, result['model_id'])
        if mesh['status'] == 'ready':
            write_frame(folder, mesh, manifest['revision'] + 1, server.store / result['model_id'])
        else:
            result['viewer_error'] = mesh['message']
        # Only the current tip can advance this session, not a fork of an old revision.
        binding.replace(server.store / result['model_id'] / '.viewer')
        if mesh['status'] == 'ready':
            result['viewer_url'] = f'{URL_PREFIX}/{token}/live/viewer.html'
    except (OSError, ValueError, KeyError, TypeError):
        result['viewer_error'] = 'Synchronisation du visualiseur impossible.'
    return result


def preview_model(server, model_id, view, *, publish_link=True):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id) or not isinstance(view, str) or view not in VIEWS:
        return {"status": "invalid", "message": "Identifiant de modèle ou vue invalide."}
    if server.sandbox is None:
        return {"status": "unavailable", "message": "Le calcul isolé est désactivé."}
    if publish_link and server.share_dir is None:
        return {"status": "unavailable", "message": "L’aperçu exige le calcul isolé et le partage temporaire."}
    model = server.store / model_id
    mesh = model / FORMATS["stl"]
    if model.is_symlink() or mesh.is_symlink() or not mesh.is_file():
        return {"status": "unavailable", "message": "Le STL de ce modèle n’est pas disponible."}
    with mesh.open("rb") as file:
        contents = file.read(MAX_MODEL_BYTES + 1)
    if not 0 < len(contents) <= MAX_MODEL_BYTES:
        return {"status": "invalid", "message": "Taille du STL invalide."}
    try:
        image = sandbox_exchange(server.sandbox, PREVIEW_PREFIX + view.encode("ascii") + b"\n" + contents,
                                 MAX_PREVIEW_BYTES)
        if not image.startswith(PNG):
            raise OSError("PNG absent")
    except (OSError, subprocess.TimeoutExpired):
        return {"status": "failed", "message": "Aperçu indisponible : maillage invalide ou trop complexe, ou service isolé indisponible."}
    if not publish_link:
        return {"status": "ready", "png_base64": b64encode(image).decode("ascii")}
    with TemporaryDirectory(prefix=".preview-", dir=server.store) as tmp:
        file = Path(tmp) / f"preview-{view}.png"
        file.write_bytes(image)
        result = publish_files(server.share_dir, server.ttl, model_id, {"png": file})
    if result["status"] == "shared":
        result["view"] = view
    return result


def read_script(store, model_id):
    if not isinstance(model_id, str) or not MODEL_ID.fullmatch(model_id):
        return {"status": "invalid", "message": "Identifiant de modèle invalide."}
    model = store / model_id
    source = model / SOURCE_NAME
    if model.is_symlink() or source.is_symlink() or not source.is_file():
        return {"status": "unavailable", "message": "Ce modèle n’a pas de script enregistré."}
    with source.open("rb") as file:
        data = file.read(MAX_PYTHON_BYTES + 1)
    if len(data) > MAX_PYTHON_BYTES:
        return {"status": "unavailable", "message": "Script enregistré trop grand."}
    metadata = model / "revision.json"
    language = "cad"
    if metadata.is_file() and not metadata.is_symlink():
        language = json.loads(metadata.read_text(encoding="utf-8")).get("language", "cad")
    return {"status": "ready", "model_id": model_id, "source": data.decode("utf-8"), "language": language}


def dispatch(data, server):
    try:
        payload = json.loads(data)
    except (ValueError, RecursionError):
        return {"status": "invalid", "message": "Demande JSON invalide."}
    if isinstance(payload, str):
        return publish(server.store, server.share_dir, server.ttl, payload)
    if isinstance(payload, dict) and "operation" in payload:
        operation = payload["operation"]
        if operation == 'preview_drawing' and payload.keys() == {'operation', 'model_id', 'size', 'add', 'remove', 'reset'}:
            return preview_drawing(server, payload)
        if operation == "share_viewer" and payload.keys() == {"operation", "model_id"}:
            return share_viewer(server, payload["model_id"])
        if operation == "view_mesh" and payload.keys() == {"operation", "model_id"}:
            return view_mesh(server.store, payload["model_id"])
        if operation == "inline_preview" and payload.keys() == {"operation", "model_id"}:
            return preview_model(server, payload["model_id"], "isometric", publish_link=False)
        if operation == "preview_model" and payload.keys() == {"operation", "model_id", "view"}:
            return preview_model(server, payload["model_id"], payload["view"])
        if operation == "read_script" and payload.keys() == {"operation", "model_id"}:
            return read_script(server.store, payload["model_id"])
        if (operation in ("build_script", "build_python")
                and payload.keys() == {"operation", "source", "parent_model_id"}
                and isinstance(payload["source"], str)):
            language = "python" if operation == "build_python" else "cad"
            build = server.build
            if language == "python":
                if server.sandbox is None:
                    return {"status": "unavailable", "message": "Le calcul Python isolé n’est pas activé."}
                def build(request_file, output):
                    run_isolated(server.sandbox, request_file, output)
            parent = payload["parent_model_id"]
            if parent is not None:
                previous = read_script(server.store, parent)
                if previous["status"] != "ready":
                    return previous
            result = process_request(data, server.store, build, source=payload["source"],
                                     parent=parent, language=language)
            return sync_viewer(server, parent, result)
        return {"status": "invalid", "message": "Opération de script invalide."}
    if isinstance(payload, dict) and 'parent_model_id' in payload:
        parent = payload.pop('parent_model_id')
        if not isinstance(parent, str) or not MODEL_ID.fullmatch(parent):
            return {'status': 'invalid', 'message': 'Identifiant parent invalide.'}
        model = server.store / parent
        if model.is_symlink() or not model.is_dir() or not (model / FORMATS['stl']).is_file():
            return {'status': 'unavailable', 'message': 'Modèle parent indisponible.'}
        result = process_request(json.dumps(payload).encode(), server.store, server.build, parent=parent)
        if result['status'] == 'generated':
            result['parent_model_id'] = parent
            state = model / '.drawing.json'
            if state.is_file() and not state.is_symlink():
                try:
                    options = json.loads(state.read_text())
                    if options.get('kind') == {'box': 'Box', 'cylinder': 'Cylinder', 'plate_with_holes': 'Plate'}[result['shape']]:
                        (server.store / result['model_id'] / '.drawing.json').write_text(json.dumps(options))
                except (OSError, ValueError):
                    result['drawing_error'] = 'Sélection des cotes non reprise.'
        return sync_viewer(server, parent, result)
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

    def __init__(self, socket_path, store, build=run_worker, listener=None, share_dir=None, ttl=10, sandbox=None):
        if not hasattr(socketserver, "UnixStreamServer"):
            raise NotImplementedError("Les sockets Unix sont nécessaires")
        self.store = store
        self.build = build
        self.share_dir = share_dir
        self.ttl = ttl
        self.sandbox = sandbox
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
    parser.add_argument("--sandbox-socket", type=Path, help="Socket privé du service Python isolé")
    args = parser.parse_args()
    if args.share_dir is not None:
        private, public = args.store.resolve(), args.share_dir.resolve()
        if (args.share_dir.is_symlink() or not public.is_dir()
                or private.is_relative_to(public) or public.is_relative_to(private)):
            parser.error("Les dossiers de stockage privé et de partage doivent être distincts et non imbriqués")
    share_options = {"share_dir": args.share_dir, "ttl": args.share_ttl, "sandbox": args.sandbox_socket}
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
