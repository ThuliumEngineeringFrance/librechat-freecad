#!/bin/sh
# Enable the host FreeCAD worker on an existing Docker Compose demo installation.
set -eu

fail() { printf '%s\n' "$*" >&2; exit 1; }
[ "$#" -eq 1 ] || fail "Usage : sh deploy/docker/install-worker.sh /chemin/vers/LibreChat"
[ "$(id -u)" -ne 0 ] || fail "Lancer sans sudo ; le script demandera sudo pour systemd uniquement."
repo=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd -P)
librechat=$(CDPATH='' cd -- "$1" && pwd -P)
python=${FREECAD_PYTHON:-$(command -v python3)}
pythonpath=${FREECAD_PYTHONPATH:-${PYTHONPATH:-}}
user=$(id -un)
plugin="$librechat/.librechat-freecad/plugin"
unit=librechat-freecad-worker
socket_dir="/run/$unit"
socket="$socket_dir/worker.sock"
store=/var/lib/librechat-freecad-worker
compose_worker="$librechat/docker-compose.freecad-worker.yaml"
share_ttl=${FREECAD_SHARE_MINUTES:-0}
share_dir=/var/lib/librechat-freecad-shares
cleanup=librechat-freecad-shares-cleanup
sandbox_enabled=${FREECAD_ENABLE_PYTHON_SANDBOX:-1}
sandbox_unit=librechat-freecad-sandbox
sandbox_endpoint="/run/$sandbox_unit/worker.sock"
sandbox_code="/usr/local/lib/$sandbox_unit"
sandbox_args=
case "$sandbox_enabled" in
    0) ;;
    1) sandbox_args="--sandbox-socket $sandbox_endpoint" ;;
    *) fail "FREECAD_ENABLE_PYTHON_SANDBOX doit valoir 0 ou 1." ;;
esac
case "$share_ttl" in 0|[1-9]|[1-5][0-9]|60) ;; *) fail "FREECAD_SHARE_MINUTES doit être compris entre 0 et 60.";; esac
share_args=
if [ "$share_ttl" -gt 0 ]; then share_args="--share-dir $share_dir --share-ttl $share_ttl"; fi

# Keep unit values literal; systemd interprets whitespace, specifiers and escapes.
for value in "$repo" "$python" "$pythonpath" "$user"; do
    case "$value" in *[!a-zA-Z0-9_./:+-]*) fail "Valeur non prise en charge dans la configuration systemd : $value";; esac
done
case "$python" in /*) ;; *) fail "FREECAD_PYTHON doit être un chemin absolu.";; esac
[ -x "$python" ] || fail "Interpréteur FreeCAD introuvable : $python"
case "$repo" in /tmp/*|/var/tmp/*) fail "Utiliser un clone permanent : systemd doit pouvoir relire le worker après redémarrage.";; esac
[ -f "$librechat/docker-compose.yml" ] && [ -f "$librechat/docker-compose.override.yaml" ] \
    && [ -f "$plugin/mcp.json" ] && [ -d "$plugin/skills/freecad-3d" ] \
    || fail "Cette commande attend l’installation Docker de la démo et son override existant."
command -v sudo >/dev/null || fail "sudo est nécessaire pour installer le service systemd."
[ -d /run/systemd/system ] || fail "systemd doit tourner sur l’hôte."
compose() { docker compose --project-directory "$librechat" -f "$librechat/docker-compose.yml" -f "$librechat/docker-compose.override.yaml" "$@"; }
compose config --services | grep -qx api || fail "Service Compose api introuvable."

scratch=$(mktemp -d)
trap 'rm -rf -- "$scratch"' EXIT
printf '%s\n' 'Vérification de FreeCAD sur l’hôte (génération et relecture des trois formats)…'
(cd "$repo"; env -u DISPLAY -u WAYLAND_DISPLAY PYTHONPATH="$pythonpath" "$python" -m worker "$scratch/demo")

# Refuse to replace any configuration not managed by this installer.
check_managed() {
    if [ -e "$1" ] || [ -L "$1" ]; then
        [ -f "$1" ] && [ ! -L "$1" ] && grep -Fxq '# Managed by librechat-freecad install-worker.sh' "$1" \
            || fail "Refus d’écraser le fichier existant : $1"
    fi
}
check_managed "$compose_worker"
for ext in service socket; do check_managed "/etc/systemd/system/$unit.$ext"; done
for ext in service timer; do check_managed "/etc/systemd/system/$cleanup.$ext"; done
check_managed "/etc/systemd/system/$sandbox_unit.socket"
check_managed "/etc/systemd/system/$sandbox_unit@.service"

if [ "$sandbox_enabled" -eq 1 ]; then
    [ -x /usr/bin/bwrap ] || fail 'Installer Bubblewrap : sudo apt install bubblewrap (ou utiliser FREECAD_ENABLE_PYTHON_SANDBOX=0 pour le mode restreint).'
    [ -f /usr/lib/freecad-python3/lib/FreeCAD.so ] || fail 'Le runtime isolé nécessite FreeCAD empaqueté pour Debian.'
    for probe in --check-timeout ''; do
        sudo systemd-run --wait --pipe --collect \
            -p "User=$user" -p "WorkingDirectory=$repo" \
            -p NoNewPrivileges=yes -p ProtectSystem=strict -p PrivateTmp=yes \
            -p 'RestrictAddressFamilies=AF_UNIX AF_NETLINK' -p PrivateNetwork=yes \
            -p MemoryMax=1G -p TasksMax=32 -p RuntimeMaxSec=30s -p KillMode=control-group \
            /usr/bin/python3 -B -m worker.sandbox_probe ${probe:+"$probe"}
    done
    cat > "$scratch/$sandbox_unit.socket" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=Private LibreChat FreeCAD sandbox socket

[Socket]
ListenStream=$sandbox_endpoint
SocketUser=$user
SocketMode=0600
Accept=yes
Backlog=1
MaxConnections=1
RemoveOnStop=yes

[Install]
WantedBy=sockets.target
EOF
    cat > "$scratch/$sandbox_unit@.service" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=Isolated FreeCAD Python job

[Service]
Type=exec
DynamicUser=yes
WorkingDirectory=$sandbox_code
ExecStart=/usr/bin/python3 -B -m worker.sandbox_service
StandardInput=socket
StandardOutput=socket
StandardError=journal
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX AF_NETLINK
MemoryMax=1G
MemorySwapMax=0
TasksMax=32
CPUQuota=100%
RuntimeMaxSec=23s
KillMode=control-group
TimeoutStopSec=1s
LimitCORE=0
UMask=0077
EOF
    systemd-analyze verify "$scratch/$sandbox_unit.socket" "$scratch/$sandbox_unit@.service"
fi

# Generate a new manifest without rewriting unrelated settings or accepting a different socket.
"$python" - "$plugin/mcp.json" "$scratch/mcp.json" "$socket" "$share_ttl" "$sandbox_enabled" "${FREECAD_AUTO_VIEWER:-0}" <<'PY'
import json
from pathlib import Path
import sys

source, dest, endpoint, ttl, sandbox_enabled, auto_viewer = sys.argv[1:]
if auto_viewer not in ('0', '1') or (auto_viewer == '1' and not int(ttl)):
    raise SystemExit('FREECAD_AUTO_VIEWER doit valoir 0 ou 1 et nécessite le partage temporaire si activé.')
config = json.loads(Path(source).read_text(encoding="utf-8"))
server = config["mcpServers"]["freecad3d"]
if server.get("type") != "stdio":
    raise SystemExit("Le serveur freecad3d doit utiliser stdio.")
env = server.setdefault("env", {})
if env.get("FREECAD_WORKER_SOCKET", endpoint) != endpoint:
    raise SystemExit("Un autre socket FreeCAD est déjà configuré.")
env["FREECAD_WORKER_SOCKET"] = endpoint
env["FREECAD_AUTO_VIEWER"] = auto_viewer
if int(ttl):
    env["FREECAD_TEMPORARY_SHARES"] = "1"
else:
    env.pop("FREECAD_TEMPORARY_SHARES", None)
if sandbox_enabled == "1":
    env["FREECAD_PYTHON_SANDBOX"] = "1"
else:
    env.pop("FREECAD_PYTHON_SANDBOX", None)
Path(dest).write_text(json.dumps(config, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
PY

if ! getent group "$unit" >/dev/null; then sudo groupadd --system "$unit"; fi
gid=$(getent group "$unit" | cut -d: -f3)
cat > "$scratch/compose.yaml" <<EOF
# Managed by librechat-freecad install-worker.sh
services:
  api:
    group_add:
      - "$gid"
    volumes:
      - type: bind
        source: $socket_dir
        target: $socket_dir
        read_only: true
        bind:
          create_host_path: false
EOF
if [ "$share_ttl" -gt 0 ]; then
    cat >> "$scratch/compose.yaml" <<EOF
      - type: bind
        source: $share_dir
        target: /app/client/dist/librechat-freecad-shares
        read_only: true
        bind:
          create_host_path: false
EOF
fi
compose -f "$scratch/compose.yaml" config --quiet
cat > "$scratch/$unit.socket" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=LibreChat FreeCAD local socket

[Socket]
ListenStream=$socket
SocketMode=0660
SocketGroup=$unit
DirectoryMode=0755
RemoveOnStop=yes
Backlog=2

[Install]
WantedBy=sockets.target
EOF
cat > "$scratch/$unit.service" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=LibreChat FreeCAD host worker
Requires=$unit.socket
After=$unit.socket

[Service]
User=$user
WorkingDirectory=$repo
Environment=PYTHONPATH=$pythonpath
Environment=HOME=$store
ExecStart=$python -m worker.socket_service --systemd $socket $store $share_args $sandbox_args
StateDirectory=$unit
StateDirectoryMode=0700
UMask=0077
NoNewPrivileges=yes
ProtectSystem=strict
PrivateTmp=yes
RestrictAddressFamilies=AF_UNIX
MemoryMax=2G
TasksMax=64
EOF
if [ "$share_ttl" -gt 0 ]; then
    printf 'ReadWritePaths=%s\n' "$share_dir" >> "$scratch/$unit.service"
    cat > "$scratch/$cleanup.service" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=Remove expired FreeCAD download copies

[Service]
Type=oneshot
User=$user
WorkingDirectory=$repo
ExecStart=$python -m worker.shares $share_dir
ProtectSystem=strict
ReadWritePaths=$share_dir
NoNewPrivileges=yes
PrivateTmp=yes
EOF
    cat > "$scratch/$cleanup.timer" <<EOF
# Managed by librechat-freecad install-worker.sh
[Unit]
Description=Clean up temporary FreeCAD shares every minute

[Timer]
OnCalendar=minutely
AccuracySec=1s
Persistent=yes

[Install]
WantedBy=timers.target
EOF
    systemd-analyze verify "$scratch/$cleanup.service" "$scratch/$cleanup.timer"
    [ ! -L "$share_dir" ] || fail "Dossier de partage inattendu : $share_dir"
    sudo install -d -o "$user" -m 0755 "$share_dir"
    sudo install -m 0644 "$scratch/$cleanup.service" "$scratch/$cleanup.timer" /etc/systemd/system/
fi
systemd-analyze verify "$scratch/$unit.service" "$scratch/$unit.socket"
sudo install -m 0644 "$scratch/$unit.service" "$scratch/$unit.socket" /etc/systemd/system/
if [ "$sandbox_enabled" -eq 1 ]; then
    sudo install -d -m 0755 "$sandbox_code/worker"
    sudo install -m 0644 "$repo/worker/sandbox_probe.py" \
        "$repo/worker/sandbox_runner.py" "$repo/worker/sandbox_service.py" \
        "$repo/worker/errors.py" "$repo/worker/preview_renderer.py" "$sandbox_code/worker/"
    sudo install -m 0644 "$scratch/$sandbox_unit.socket" "$scratch/$sandbox_unit@.service" /etc/systemd/system/
fi
sudo systemctl daemon-reload
if [ "$sandbox_enabled" -eq 1 ]; then
    sudo systemctl enable "$sandbox_unit.socket"
    sudo systemctl restart "$sandbox_unit.socket"
    printf '%s\n' 'Vérification du service Python isolé via son socket privé…'
    if ! (cd "$repo" && /usr/bin/python3 -B - "$sandbox_endpoint" "$scratch" <<'PY'
from pathlib import Path
import sys

from worker.socket_service import run_isolated

endpoint, directory = map(Path, sys.argv[1:])
source = directory / "sandbox-smoke.py"
source.write_text("import Part\nresult = Part.makeBox(20, 15, 10)\n", encoding="utf-8")
run_isolated(endpoint, source, directory / "sandbox-exports")
PY
    ); then
        sudo systemctl disable --now "$sandbox_unit.socket"
        fail 'Le service Python isolé n’a pas passé son test ; vérifier son journal systemd.'
    fi
else
    if [ -f "/etc/systemd/system/$sandbox_unit.socket" ]; then
        sudo systemctl disable --now "$sandbox_unit.socket"
    fi
fi
if [ "$share_ttl" -gt 0 ]; then
    sudo systemctl start "$cleanup.service"
    sudo systemctl enable --now "$cleanup.timer"
fi
sudo systemctl enable --now "$unit.socket"
if systemctl is-active --quiet "$unit.service"; then sudo systemctl restart "$unit.service"; fi
[ -S "$socket" ] || fail "Le socket systemd n’a pas été créé : $socket"

# Replace files inside the mounted plugin directory, preserving the local manifest mode.
install -m 0644 "$repo/plugin/librechat-freecad/server/main.py" \
    "$repo/plugin/librechat-freecad/server/worker_client.py" \
    "$repo/plugin/librechat-freecad/server/cad.min.js" \
    "$repo/plugin/librechat-freecad/server/model-viewer.html" "$plugin/server/"
install -m 0644 "$repo/plugin/librechat-freecad/skills/freecad-3d/SKILL.md" "$plugin/skills/freecad-3d/SKILL.md"
manifest_tmp=$(mktemp "$plugin/.mcp.XXXXXX")
cat "$scratch/mcp.json" > "$manifest_tmp"
chmod --reference="$plugin/mcp.json" "$manifest_tmp"
mv -f -- "$manifest_tmp" "$plugin/mcp.json"
install -m 0644 "$scratch/compose.yaml" "$compose_worker"
compose -f "$compose_worker" up -d --no-deps --force-recreate api
if [ "$sandbox_enabled" -eq 1 ]; then
    printf '%s\n' 'Calcul Python isolé activé. Ajouter build_freecad_python dans l’Agent Builder.'
fi

# Check access as the effective API user, without spending CPU on a model or creating files.
compose -f "$compose_worker" exec -T api node -e '
const socket = require("node:net").createConnection(process.argv[1]);
let body = "";
socket.setTimeout(15000);
socket.on("connect", () => socket.write("{}\n"));
socket.on("data", chunk => { body += chunk; });
socket.on("end", () => {
  if (JSON.parse(body).status !== "invalid") throw new Error("Unexpected FreeCAD response");
});
socket.on("timeout", () => socket.destroy(new Error("FreeCAD worker timeout")));
' "$socket"
printf '%s\n' 'Worker connecté. Ajouter generate_model dans l’Agent Builder. Les originaux restent privés sur l’hôte.'
printf '%s\n' 'Ajouter preview_drawing pour afficher et coter les plans dans le chat (TechDraw et python3-cairosvg requis).'
if [ "$share_ttl" -gt 0 ]; then
    printf '%s\n' 'Ajouter share_viewer pour la vue 3D synchronisée (lien public de 60 min, révisions incluses).'
    printf 'Ajouter aussi share_model. Copies publiques par lien pendant environ %s min.\n' "$share_ttl"
fi
