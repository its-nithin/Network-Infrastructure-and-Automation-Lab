#!/usr/bin/env bash
# One-time setup of Ubuntu in WSL. Run with: bash scripts/setup-wsl.sh
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

CLAB_VERSION=0.83.0
CLAB_SHA256=679bce04e29f9f96784b6415d04675bb57ab52ffac3a63277f6157ee3635b998
MODULES=(8021q br_netfilter bridge dummy sch_netem xt_conntrack)

if [ "${1:-}" != --as-root ]; then
    [ "$(id -u)" -ne 0 ] || die "run this as your normal user, without sudo"
    [ "$(uname -m)" = x86_64 ] || die "this script only supports x86-64"
    # Installing Docker starts it, and that changes the shared firewall rules. Check before
    # switching to root, because sudo usually drops Windows programs such as wsl.exe from the PATH.
    require_wsl_to_ourselves
    echo "Installing Docker, Containerlab and a few packages. This needs your Ubuntu password."
    exec sudo bash "${BASH_SOURCE[0]}" --as-root
fi
[ "$(id -u)" -eq 0 ] && [ -n "${SUDO_USER:-}" ] && [ "$SUDO_USER" != root ] ||
    die "run this as your normal user: bash scripts/setup-wsl.sh"

echo "==> Installing packages"
apt-get update -q
apt-get install -y -q ca-certificates curl docker.io python3-jinja2 python3-yaml

echo "==> Loading kernel modules now and at every start"
printf '%s\n' "${MODULES[@]}" >/etc/modules-load.d/netlab.conf
modprobe -a "${MODULES[@]}"

if [ "$(dpkg-query -W -f='${Version}' containerlab 2>/dev/null || true)" = "$CLAB_VERSION" ]; then
    echo "==> Containerlab $CLAB_VERSION is already installed"
else
    echo "==> Installing Containerlab $CLAB_VERSION"
    work="$(mktemp -d)"
    trap 'rm -rf "$work"' EXIT
    chmod 755 "$work"
    package="containerlab_${CLAB_VERSION}_linux_amd64.deb"
    curl -fsSL -o "$work/$package" \
        "https://github.com/srl-labs/containerlab/releases/download/v${CLAB_VERSION}/$package"
    echo "$CLAB_SHA256  $work/$package" | sha256sum --check --quiet || die "Containerlab download failed its checksum"
    apt-get install -y -q "$work/$package"
fi

echo "==> Letting $SUDO_USER run the lab without sudo"
groupadd -rf clab_admins
usermod -aG docker,clab_admins "$SUDO_USER"

# Docker would otherwise start with Ubuntu and change the network under your other WSL labs.
echo "==> Turning off Docker's automatic start"
systemctl disable --quiet docker.service docker.socket
systemctl start docker.service
require_native_docker

containerlab version | grep -i version
docker --version
echo
echo "Setup finished. Run 'wsl --shutdown' in PowerShell so your new group memberships apply."
