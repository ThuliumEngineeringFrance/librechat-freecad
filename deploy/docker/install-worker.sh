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

# Generate a new manifest without rewriting unrelated settings or accepting a different socket.
"$python" - "$plugin/mcp.json" "$scratch/mcp.json" "$socket" <<'PY'
import json
from pathlib import Path
import sys

source, dest, endpoint = sys.argv[1:]
config = json.loads(Path(source).read_text(encoding="utf-8"))
server = config["mcpServers"]["freecad3d"]
if server.get("type") != "stdio":
    raise SystemExit("Le serveur freecad3d doit utiliser stdio.")
env = server.setdefault("env", {})
if env.get("FREECAD_WORKER_SOCKET", endpoint) != endpoint:
    raise SystemExit("Un autre socket FreeCAD est déjà configuré.")
env["FREECAD_WORKER_SOCKET"] = endpoint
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
ExecStart=$python -m worker.socket_service --systemd $socket $store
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
systemd-analyze verify "$scratch/$unit.service" "$scratch/$unit.socket"
sudo install -m 0644 "$scratch/$unit.service" "$scratch/$unit.socket" /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now "$unit.socket"
if systemctl is-active --quiet "$unit.service"; then sudo systemctl restart "$unit.service"; fi
[ -S "$socket" ] || fail "Le socket systemd n’a pas été créé : $socket"

# Replace files inside the mounted plugin directory, preserving the local manifest mode.
install -m 0644 "$repo/plugin/librechat-freecad/server/main.py" "$repo/plugin/librechat-freecad/server/worker_client.py" "$plugin/server/"
install -m 0644 "$repo/plugin/librechat-freecad/skills/freecad-3d/SKILL.md" "$plugin/skills/freecad-3d/SKILL.md"
manifest_tmp=$(mktemp "$plugin/.mcp.XXXXXX")
cat "$scratch/mcp.json" > "$manifest_tmp"
chmod --reference="$plugin/mcp.json" "$manifest_tmp"
mv -f -- "$manifest_tmp" "$plugin/mcp.json"
install -m 0644 "$scratch/compose.yaml" "$compose_worker"
compose -f "$compose_worker" up -d --no-deps api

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
printf '%s\n' 'Worker connecté. Ajouter generate_model dans l’Agent Builder. Les exports restent privés sur l’hôte.'
