#!/bin/sh
set -eu
umask 077

if [ "$(id -u)" -eq 0 ]; then
    echo 'Lancer sans sudo, avec le compte Linux qui hébergera le service.' >&2
    exit 1
fi

case "${1:-}" in
    '') start=false ;;
    --start) start=true ;;
    *) printf 'Utilisation : sh %s [--start]\n' "$0" >&2; exit 2 ;;
esac

source_dir=$(CDPATH='' cd -- "$(dirname -- "$0")/../.." && pwd)
app_dir="$HOME/.local/share/librechat-freecad"
config_dir="$HOME/.config/librechat-freecad"
unit_dir="$HOME/.config/systemd/user"
config_file="$config_dir/service.env"

if "$start" && [ ! -e "$config_file" ] && [ -z "${FREECAD_PUBLIC_URL:-}" ]; then
    echo 'Renseigner FREECAD_PUBLIC_URL avec l’URL HTTPS publique pour le premier démarrage.' >&2
    exit 1
fi

if ! command -v python3 >/dev/null || ! python3 -c 'import sys; sys.exit(sys.version_info < (3, 10))'; then
    echo 'Python 3.10 ou ultérieur et le module venv sont requis.' >&2
    exit 1
fi
if ! command -v openssl >/dev/null; then
    echo 'OpenSSL est requis pour générer la clé MCP.' >&2
    exit 1
fi

mkdir -p "$app_dir/server" "$app_dir/data/demo" "$config_dir" "$unit_dir"
python3 -m venv "$app_dir/venv"
"$app_dir/venv/bin/python" -m pip install -r "$source_dir/plugin/librechat-freecad/server/requirements.txt"
cp "$source_dir"/plugin/librechat-freecad/server/*.py "$app_dir/server/"
for file in demo-box.FCStd demo-box.step demo-box.stl; do
    test -s "$source_dir/deploy/native/demo/$file"
    cp "$source_dir/deploy/native/demo/$file" "$app_dir/data/demo/"
done
cp "$source_dir/deploy/native/librechat-freecad.service" "$unit_dir/"

if [ ! -e "$config_file" ]; then
    public_url=${FREECAD_PUBLIC_URL:-https://chat.example.com/freecad}
    token=$(openssl rand -hex 32)
    # Keep the value literal in systemd's EnvironmentFile.
    case "$public_url" in
        *[!a-zA-Z0-9.:/-]*) echo 'URL HTTPS invalide.' >&2; exit 1 ;;
    esac
    (CDPATH='' cd -- "$app_dir/server" && "$app_dir/venv/bin/python" -c \
        'import sys; from pathlib import Path; from remote import create_app
try:
    create_app(sys.argv[1], "0" * 64, Path(sys.argv[2]))
except ValueError as error:
    sys.exit(str(error))' "$public_url" "$app_dir/data/demo")
    printf 'FREECAD_PUBLIC_URL=%s\nFREECAD_MCP_TOKEN=%s\n' "$public_url" "$token" > "$config_file"
fi

printf 'Configuration : %s\n' "$config_file"
if "$start"; then
    systemctl --user daemon-reload
    systemctl --user enable librechat-freecad.service
    systemctl --user restart librechat-freecad.service
else
    printf '%s\n' 'Renseigner le domaine HTTPS, puis lancer :' \
        'systemctl --user daemon-reload' \
        'systemctl --user enable --now librechat-freecad.service'
fi
