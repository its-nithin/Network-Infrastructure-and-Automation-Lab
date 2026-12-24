#!/usr/bin/env bash
# One-time setup of Ubuntu in WSL. Run with: bash scripts/setup-wsl.sh
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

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
apt-get install -y -q ca-certificates curl docker.io iptables python3-jinja2 python3-yaml

echo "==> Loading kernel modules now and at every start"
printf '%s\n' "${KERNEL_MODULES[@]}" >/etc/modules-load.d/netlab.conf
modprobe -a "${KERNEL_MODULES[@]}"

install_containerlab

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
