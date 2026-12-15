#!/bin/sh
set -eu
umask 022

fail() { printf '%s\n' "$*" >&2; exit 1; }

[ "$(id -u)" -ne 0 ] || fail 'Lancer sans sudo, avec le compte qui exécute LibreChat.'
[ "$#" -le 1 ] || fail "Utilisation : sh $0 [dossier-LibreChat]"
source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd -P)
librechat_dir=$(CDPATH='' cd -- "${1:-.}" && pwd -P)
[ -f "$librechat_dir/api/server/index.js" ] && [ -f "$librechat_dir/client/dist/index.html" ] ||
    fail 'Indiquer le dossier d’une installation native de LibreChat avec son client déjà compilé.'
grep -q initializeDeploymentPlugins "$librechat_dir/api/server/index.js" ||
    fail 'Cette installation LibreChat ne semble pas prendre en charge les Agent Plugins.'
command -v python3 >/dev/null && python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))' ||
    fail 'Python 3.10+ est requis (Debian : installer python3 et python3-venv).'

plugins_dir=${DEPLOYMENT_PLUGINS_DIR:-plugin}
case "$plugins_dir" in /*) ;; *) plugins_dir="$librechat_dir/$plugins_dir" ;; esac
plugin_dir="$plugins_dir/librechat-freecad"
static_dir="$librechat_dir/client/dist/librechat-freecad-demo"
package_dir="$source_dir/plugin/librechat-freecad"

for dir in "$plugin_dir" "$static_dir"; do
    [ ! -L "$dir" ] || fail "Refus d’installer dans un lien symbolique : $dir"
    if [ -e "$dir" ] && [ ! -f "$dir/.librechat-freecad-installed" ]; then
        fail "Dossier déjà présent, non géré par cet installateur : $dir"
    fi
done
for file in demo-box.stl demo-box.step demo-box.FCStd; do
    [ -s "$source_dir/deploy/native/demo/$file" ] || fail "Export absent : $file"
done

mkdir -p "$plugin_dir/server" "$plugin_dir/skills/freecad-3d" "$static_dir"
touch "$plugin_dir/.librechat-freecad-installed" "$static_dir/.librechat-freecad-installed"
# LibreChat refuses a command path that resolves outside the package. Do not symlink Python.
python3 -m venv --copies "$plugin_dir/.venv" || fail 'Installer le module venv (Debian : sudo apt install python3-venv).'
"$plugin_dir/.venv/bin/python3" -m pip install -r "$package_dir/server/requirements.txt"
install -m 644 "$package_dir/server/main.py" "$package_dir/server/demo_files.py" "$plugin_dir/server/"
install -m 644 "$package_dir/skills/freecad-3d/SKILL.md" "$plugin_dir/skills/freecad-3d/"
for file in demo-box.stl demo-box.step demo-box.FCStd; do
    install -m 644 "$source_dir/deploy/native/demo/$file" "$static_dir/"
done
install -m 644 "$source_dir/deploy/native/downloads.html" "$static_dir/downloads.html"

"$plugin_dir/.venv/bin/python3" - "$package_dir/mcp.json" "$plugin_dir/mcp.json" "$static_dir" <<'PY'
import json
from pathlib import Path
import sys

source, target, static_dir = sys.argv[1:]
config = json.loads(Path(source).read_text(encoding="utf-8"))
server = config["mcpServers"]["freecad3d"]
server["command"] = "./.venv/bin/python3"
server["env"] = {"FREECAD_DEMO_STATIC_DIR": static_dir}
Path(target).write_text(json.dumps(config, indent=2) + "\n", encoding="utf-8")
PY
install -m 644 "$package_dir/plugin.json" "$plugin_dir/"

printf 'Plugin installé : %s\nExports publics : %s\n' "$plugin_dir" "$static_dir"
printf '%s\n' 'Redémarrer LibreChat avec la méthode habituelle, puis ajouter get_demo_downloads et la Skill freecad-3d à un agent.'
