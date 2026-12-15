"""One-shot systemd socket service for an isolated FreeCAD Python build."""

import os
from pathlib import Path
import selectors
import subprocess
import sys
from tempfile import TemporaryFile
from time import monotonic

from .sandbox_probe import sandbox_command
from .sandbox_runner import HEADER, MAX_EXPORT_BYTES, NAMES


MAX_PYTHON_BYTES = 5000
BUILD_SECONDS = 20


def unpack_exports(data):
    if len(data) < HEADER.size:
        raise ValueError("En-tête des exports manquant")
    sizes = HEADER.unpack_from(data)
    if not all(sizes) or sum(sizes) > MAX_EXPORT_BYTES or len(data) != HEADER.size + sum(sizes):
        raise ValueError("Cadre des exports invalide")
    position = HEADER.size
    for name, size in zip(NAMES, sizes, strict=True):
        yield name, data[position:position + size]
        position += size


def capture(argv, fds):
    deadline = monotonic() + BUILD_SECONDS
    limit = HEADER.size + MAX_EXPORT_BYTES
    with subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, pass_fds=fds, env={}) as process:
        try:
            data = bytearray()
            with selectors.DefaultSelector() as selector:
                selector.register(process.stdout, selectors.EVENT_READ)
                while True:
                    remaining = deadline - monotonic()
                    if remaining <= 0 or not selector.select(remaining):
                        raise subprocess.TimeoutExpired(argv[0], BUILD_SECONDS)
                    chunk = os.read(process.stdout.fileno(), min(65536, limit + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > limit:
                        raise ValueError("Exports trop volumineux")
            if process.wait(timeout=max(0, deadline - monotonic())):
                raise ValueError("Échec du calcul FreeCAD isolé")
            return bytes(data)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait()


def build(source, *, runtime_prefix=None):
    if not source or len(source) > MAX_PYTHON_BYTES:
        raise ValueError("Taille du script invalide")
    with TemporaryFile() as passwd, TemporaryFile() as script, TemporaryFile() as model:
        passwd.write(f"freecad:x:{os.getuid()}:{os.getgid()}:FreeCAD:/tmp:/nonexistent\n".encode("ascii"))
        script.write(Path(__file__).with_name("sandbox_runner.py").read_bytes())
        model.write(source)
        for handle in (passwd, script, model):
            handle.seek(0)
        args, lib = sandbox_command(passwd.fileno(), script.fileno(),
                                    runtime_prefix=runtime_prefix, source_fd=model.fileno())
        data = capture(args + [lib], (passwd.fileno(), script.fileno(), model.fileno()))
    for _ in unpack_exports(data):
        pass
    return data


def main():
    try:
        source = sys.stdin.buffer.read(MAX_PYTHON_BYTES + 1)
        data = build(source)
        sys.stdout.buffer.write(data)
        sys.stdout.buffer.flush()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        raise SystemExit(1) from None


if __name__ == "__main__":
    main()
