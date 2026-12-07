#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

action=archive
port=8088
subnet=
open_browser=true
images=auto
load=true

usage() {
    cat <<'EOF'
Usage: ./demo.sh [--live|--stop] [--port PORT] [--subnet CIDR]
                 [--build|--pull|--offline] [--no-load] [--no-open]
With no options, open the offline recording of a real run. Docker is needed only for --live and --stop.
EOF
}

while (($#)); do
    case "$1" in
        --live) action=live ;;
        --stop) action=stop ;;
        --port|--subnet)
            if (($# < 2)); then usage >&2; exit 2; fi
            if [[ $1 == --port ]]; then port=$2; else subnet=$2; fi
            shift ;;
        --no-open) open_browser=false ;;
        --no-load) load=false ;;
        --offline) images=offline ;;
        --pull) images=pull ;;
        --build) images=build ;;
        -h|--help) usage; exit 0 ;;
        *) usage >&2; exit 2 ;;
    esac
    shift
done

if ! [[ $port =~ ^[1-9][0-9]{0,4}$ ]] || ((port > 65535)); then
    echo "Invalid --port (expected 1 through 65535)." >&2
    exit 2
fi

if [[ $action == archive ]]; then
    target="$PWD/demo/index.html"
    if [[ ! -r $target ]]; then echo "Missing demo/index.html." >&2; exit 1; fi
else
    if ! command -v docker >/dev/null || ! docker compose version >/dev/null || ! docker info >/dev/null 2>&1; then
        echo "Start Docker Engine or Docker Desktop and check docker compose version." >&2
        exit 1
    fi
    export API_PORT=$port COMPOSE_SUBNET=$subnet
    compose=(docker compose --env-file demo/settings.env -p pgforecast-demo -f compose.yaml -f demo/live.yaml)
    if [[ $action == stop ]]; then
        "${compose[@]}" --profile load stop
        exit 0
    fi

    have_images() {
        docker image inspect pgforecast-demo-postgres:portable pgforecast-demo-app:portable >/dev/null 2>&1
    }
    if [[ $images == pull ]]; then
        for component in postgres app; do
            source="ghcr.io/levipanic/postgresql-analyse-bench-$component:demo"
            docker pull "$source"
            docker tag "$source" "pgforecast-demo-$component:portable"
        done
    elif [[ $images == build ]] || { [[ $images == auto ]] && ! have_images; }; then
        "${compose[@]}" build postgres api
    elif ! have_images; then
        echo "Portable images not found. Import the image archive with docker load -i FILE or start with --build." >&2
        exit 1
    fi

    if ! "${compose[@]}" up -d --wait --wait-timeout 120 --pull never --no-build api collector scheduler; then
        echo "Start failed. Check the Compose output; try another --port or an unused --subnet if necessary." >&2
        exit 1
    fi
    "${compose[@]}" exec -T api python -c \
        "import json, urllib.request; assert json.load(urllib.request.urlopen('http://127.0.0.1:8000/api/v1/status', timeout=8))['storage_state'] == 'ready'"
    if $load; then
        "${compose[@]}" up -d --pull never --no-build load
    fi
    target="http://127.0.0.1:$port/"
fi

printf '%s\n' "$target"
if $open_browser; then
    if command -v xdg-open >/dev/null; then
        xdg-open "$target" >/dev/null 2>&1 || true
    elif command -v open >/dev/null; then
        open "$target" >/dev/null 2>&1 || true
    fi
fi
