"""Check Bubblewrap and Debian's headless FreeCAD; never execute submitted code."""

import argparse
import os
from pathlib import Path
import select
import subprocess
from tempfile import TemporaryFile


BWRAP = Path("/usr/bin/bwrap")
FREECAD_LIB = "/usr/lib/freecad-python3/lib"
SCRATCH_BYTES = 32 * 1024 * 1024
NAMESPACES = ("user", "mnt", "pid", "net", "ipc", "uts")
CHILD_READY = b"child-ready\n"

PROBE = """
import errno
import os
from pathlib import Path
import sys

# Namespace IDs are supplied by the trusted parent, not by a request.
for name, host_id in zip(("user", "mnt", "pid", "net", "ipc", "uts"), sys.argv[4:], strict=True):
    if os.readlink(f"/proc/self/ns/{name}") == host_id:
        raise SystemExit(f"Espace de noms non isolé : {name}")
for name in ("home", "run", "var", "mnt", "etc/shadow", "etc/hostname", "sys", "usr/local"):
    if Path("/", name).exists():
        raise SystemExit(f"Chemin hôte visible : /{name}")
interfaces = {line.split(":", 1)[0].strip()
              for line in Path("/proc/net/dev").read_text().splitlines()[2:]}
if interfaces != {"lo"}:
    raise SystemExit(f"Interfaces réseau inattendues : {sorted(interfaces)}")
if "FREECAD_PROBE_HOST_ONLY" in os.environ:
    raise SystemExit("Variable d’environnement de l’hôte héritée.")
status = dict(line.split(":", 1) for line in Path("/proc/self/status").read_text().splitlines())
if status["NoNewPrivs"].strip() != "1" or int(status["CapEff"], 16):
    raise SystemExit("Privilèges inattendus dans l’environnement isolé.")
for path, flags in (("/.freecad-sandbox-probe", os.O_CREAT | os.O_EXCL),
                    ("/usr/lib/.freecad-sandbox-probe", os.O_CREAT | os.O_EXCL),
                    ("/input/probe.py", 0)):
    try:
        os.close(os.open(path, os.O_WRONLY | flags, 0o600))
    except OSError as exc:
        if exc.errno not in (errno.EROFS, errno.EACCES, errno.EPERM):
            raise
    else:
        raise SystemExit(f"Chemin accessible en écriture : {path}")
output = Path("/tmp")
scratch = os.statvfs(output)
if scratch.f_blocks * scratch.f_frsize > int(sys.argv[3]):
    raise SystemExit("Espace temporaire non borné.")
(output / "probe").write_text("ok")
if sys.argv[1] == "timeout":
    import time

    if os.fork() == 0:
        os.setsid()
        os.write(1, b"child-ready\\n")
    while True:
        time.sleep(60)
if sys.argv[1] == "kernel":
    print("Isolation de base vérifiée (FreeCAD non testé).")
    raise SystemExit(0)

sys.path.insert(0, sys.argv[2])
import FreeCAD
import Mesh
import MeshPart
import Part

doc = FreeCAD.newDocument("Probe")
try:
    obj = doc.addObject("Part::Feature", "ProbeBox")
    obj.Shape = Part.makeBox(20, 15, 10)
    doc.recompute()
    doc.saveAs(str(output / "probe.FCStd"))
    obj.Shape.exportStep(str(output / "probe.step"))
    mesh = MeshPart.meshFromShape(Shape=obj.Shape, LinearDeflection=0.1,
                                  AngularDeflection=0.2, Relative=False)
    mesh.write(str(output / "probe.stl"))
finally:
    FreeCAD.closeDocument(doc.Name)
doc = FreeCAD.openDocument(str(output / "probe.FCStd"))
try:
    if not doc.getObject("ProbeBox").Shape.isValid():
        raise SystemExit("FCStd invalide.")
finally:
    FreeCAD.closeDocument(doc.Name)
shape = Part.Shape()
shape.read(str(output / "probe.step"))
if not shape.isValid() or not shape.Solids:
    raise SystemExit("STEP invalide.")
mesh = Mesh.Mesh(str(output / "probe.stl"))
if not mesh.CountFacets or not mesh.isSolid():
    raise SystemExit("STL invalide ou ouvert.")
print(f"FreeCAD {'.'.join(FreeCAD.Version()[:3])} : FCStd, STEP et STL générés et relus dans le bac à sable.")
"""


def sandbox_command(passwd_fd, script_fd, *, runtime_prefix=None, freecad=True, source_fd=None, mesh_fd=None):
    python = "/usr/bin/python3"
    freecad_lib = FREECAD_LIB
    args = [str(BWRAP), "--unshare-user", "--disable-userns", "--unshare-pid",
            "--unshare-net", "--unshare-ipc", "--unshare-uts", "--die-with-parent",
            "--new-session", "--clearenv", "--cap-drop", "ALL",
            "--ro-bind", str(Path("/usr/bin/python3").resolve()), "/usr/bin/python3",
            "--ro-bind", "/usr/lib", "/usr/lib",
            "--symlink", "usr/lib", "/lib",
            "--perms", "0444", "--ro-bind-data", str(passwd_fd), "/etc/passwd",
            "--perms", "0444", "--ro-bind-data", str(script_fd), "/input/probe.py"]
    if Path("/usr/lib64").is_dir():
        args += ["--ro-bind", "/usr/lib64", "/usr/lib64", "--symlink", "usr/lib64", "/lib64"]
    if runtime_prefix is not None:
        args += ["--ro-bind", str(runtime_prefix), "/runtime"]
        python, freecad_lib = "/runtime/bin/python", "/runtime/lib"
    elif freecad:
        args += ["--ro-bind-try", "/usr/share/freecad", "/usr/share/freecad"]
    if source_fd is not None:
        args += ["--perms", "0444", "--ro-bind-data", str(source_fd), "/input/model.py"]
    if mesh_fd is not None:
        args += ["--perms", "0444", "--ro-bind-data", str(mesh_fd), "/input/model.stl"]
    args += ["--proc", "/proc", "--dev", "/dev", "--size", str(SCRATCH_BYTES),
             "--tmpfs", "/tmp", "--remount-ro", "/", "--chdir", "/tmp",
             "--setenv", "HOME", "/tmp", "--setenv", "LC_ALL", "C",
             "--setenv", "QT_QPA_PLATFORM", "offscreen", "--",
             python, "-I", "-B", "/input/probe.py"]
    return args, freecad_lib


def command(mode, passwd_fd, script_fd, runtime_prefix=None):
    args, freecad_lib = sandbox_command(passwd_fd, script_fd, runtime_prefix=runtime_prefix,
                                        freecad=mode == "freecad")
    return args + [mode, freecad_lib, str(SCRATCH_BYTES),
                   *(os.readlink(f"/proc/self/ns/{name}") for name in NAMESPACES)]


def check_timeout(argv, options):
    # The detached child holds stdout open. EOF after killing bwrap confirms
    # that even this child, outside the main process group, was cleaned up.
    with subprocess.Popen(argv, **options, stdout=subprocess.PIPE, bufsize=0) as process:
        try:
            if (not select.select([process.stdout], [], [], 5)[0]
                    or process.stdout.read(len(CHILD_READY)) != CHILD_READY):
                raise OSError("Le processus enfant du prétest n’a pas démarré.")
            try:
                process.wait(timeout=1)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=5)
            else:
                raise OSError("La tâche s’est arrêtée avant le délai attendu.")
            if not select.select([process.stdout], [], [], 5)[0] or process.stdout.read(1) != b"":
                raise OSError("Le processus enfant a survécu à l’arrêt de Bubblewrap.")
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    print("Délai vérifié : arrêt de la tâche et de son processus enfant détaché.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--kernel-only", action="store_true", help="Ne pas charger FreeCAD")
    modes.add_argument("--check-timeout", action="store_true", help="Vérifier l’arrêt d’un enfant détaché")
    parser.add_argument("--runtime-prefix", type=Path,
                        help="Utiliser un environnement FreeCAD dédié (développement local uniquement)")
    args = parser.parse_args()
    mode = "timeout" if args.check_timeout else "kernel" if args.kernel_only else "freecad"
    if mode != "freecad" and args.runtime_prefix is not None:
        parser.error("--runtime-prefix nécessite le mode FreeCAD")
    if not BWRAP.is_file():
        parser.exit(1, "Bubblewrap absent : installer le paquet Debian bubblewrap.\n")
    prefix = args.runtime_prefix
    freecad_lib = Path(FREECAD_LIB)
    if prefix is not None:
        prefix = prefix.resolve()
        freecad_lib = prefix / "lib"
        if not (prefix / "bin/python").is_file():
            parser.error("Le runtime dédié doit contenir bin/python")
    if mode == "freecad" and not (freecad_lib / "FreeCAD.so").is_file():
        parser.exit(1, f"FreeCAD.so absent de {freecad_lib}.\n")
    try:
        # FreeCAD may resolve HOME via getpwuid(); never mount the host's passwd file.
        with TemporaryFile() as passwd, TemporaryFile() as script:
            passwd.write(f"freecad:x:{os.getuid()}:{os.getgid()}:FreeCAD:/tmp:/nonexistent\n".encode("ascii"))
            script.write(PROBE.encode("utf-8"))
            passwd.seek(0)
            script.seek(0)
            fds = (passwd.fileno(), script.fileno())
            argv = command(mode, *fds, prefix)
            options = {"stdin": subprocess.DEVNULL, "pass_fds": fds,
                       "env": {"FREECAD_PROBE_HOST_ONLY": "probe"}}
            if mode == "timeout":
                check_timeout(argv, options)
            else:
                subprocess.run(argv, **options, timeout=25, check=True)
    except subprocess.TimeoutExpired:
        parser.exit(1, "Délai de supervision du prétest dépassé.\n")
    except subprocess.CalledProcessError as exc:
        parser.exit(1, f"Prétest d’isolation en échec (code {exc.returncode}).\n")
    except OSError as exc:
        parser.exit(1, f"Prétest d’isolation en échec : {exc}.\n")


if __name__ == "__main__":
    main()
