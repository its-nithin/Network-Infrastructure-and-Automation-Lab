#!/usr/bin/env bash
# Prepare a GitHub runner: a throwaway Ubuntu machine that already has Docker. Don't run this on your own computer.
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/common.sh"

[ "${GITHUB_ACTIONS:-}" = true ] || die "this script is only for GitHub Actions. On your own PC, use scripts/setup-wsl.sh"

echo "==> Loading kernel modules"
if ! sudo modprobe -a "${KERNEL_MODULES[@]}"; then
    # GitHub's kernel leaves out less common modules, such as the one that drops packets.
    sudo apt-get update -q
    sudo apt-get install -y -q "linux-modules-extra-$(uname -r)"
    sudo modprobe -a "${KERNEL_MODULES[@]}"
fi

case "${1:-}" in
    smoke)
        # Ubuntu blocks this for normal users by default, and the smoke test needs it to run without root.
        if [ -e /proc/sys/kernel/apparmor_restrict_unprivileged_userns ]; then
            echo "==> Allowing user namespaces"
            sudo sysctl -w kernel.apparmor_restrict_unprivileged_userns=0
        fi
        ;;
    lab)
        sudo bash -c 'set -euo pipefail; source "$1"; install_containerlab' _ "$(dirname "${BASH_SOURCE[0]}")/common.sh"
        # Containerlab only runs for this group.
        sudo groupadd -rf clab_admins
        sudo usermod -aG clab_admins "$(id -un)"
        ;;
    *) die "say what to prepare for: smoke or lab" ;;
esac
