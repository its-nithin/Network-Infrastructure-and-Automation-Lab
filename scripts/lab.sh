#!/usr/bin/env bash
# Build and control the lab from Ubuntu in WSL. Run without arguments for help.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# A Linux folder: the project path has a space and "&", and /mnt/c has limited permissions.
RUN_DIR="${NETLAB_RUN_DIR:-$HOME/netlab}"
TOPOLOGY="$RUN_DIR/topology.clab.yml"
PREFIX=clab-netlab

usage() {
    cat <<EOF
Usage: scripts/lab.sh COMMAND

  render       generate the lab files in $RUN_DIR
  smoke        test the generated setup without Docker
  deploy       build the images and start all nodes from scratch
  status       list the nodes
  shell NODE   open a shell on a node, for example: shell hq-r1
  destroy      remove all nodes
EOF
}

require_containerlab() {
    command -v containerlab >/dev/null || die "Containerlab isn't installed. Run: bash scripts/setup-wsl.sh"
}

render() {
    (cd "$ROOT" && python3 -m netlab render --out "$RUN_DIR")
}

smoke() {
    # Not $RUN_DIR: running containers have its files mounted.
    local folder
    folder="$(mktemp -d)"
    trap "rm -rf '$folder'" EXIT
    (cd "$ROOT" && python3 -m netlab render --out "$folder" && python3 tests/smoke_netns.py "$folder")
}

start_docker() {
    if ! systemctl is-active --quiet docker.service; then
        echo "Starting Docker (needs sudo)"
        sudo systemctl start docker.service
    fi
    require_native_docker
}

deploy() {
    require_wsl_to_ourselves
    require_containerlab
    start_docker
    render
    docker build -t netlab/router:0.1 "$ROOT/images/router"
    docker build -t netlab/node:0.1 "$ROOT/images/node"
    containerlab deploy --reconfigure -t "$TOPOLOGY"

    # Run the setup here, not through Containerlab's "exec", so that a failure stops the deploy.
    local folder node
    for folder in "$RUN_DIR"/nodes/*/; do
        node="$(basename "$folder")"
        docker exec "$PREFIX-$node" sh /netlab/setup.sh || die "setup failed on $node"
    done
    echo "All nodes are set up."
    echo "Keep an Ubuntu terminal open: WSL stops Ubuntu, and this lab, seconds after the last one closes."
}

require_deployment() {
    require_containerlab
    [ -f "$TOPOLOGY" ] || die "nothing deployed yet. Run: scripts/lab.sh deploy"
}

case "${1:-}" in
    render) render ;;
    smoke) smoke ;;
    deploy) deploy ;;
    status) require_deployment && containerlab inspect -t "$TOPOLOGY" ;;
    shell)
        [ -n "${2:-}" ] || die "which node? For example: scripts/lab.sh shell hq-r1"
        docker exec -it "$PREFIX-$2" sh
        ;;
    destroy) require_deployment && containerlab destroy --cleanup -t "$TOPOLOGY" ;;
    "" | help | -h | --help) usage ;;
    *) usage >&2 && exit 2 ;;
esac
