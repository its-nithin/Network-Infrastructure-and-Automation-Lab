# shellcheck shell=bash
# Shared by the other scripts. Source this file, don't run it.

# WSL distros that can't run at the same time as this lab, separated by spaces.
# Set NETLAB_CONFLICTING_DISTROS to an empty value on a machine without WSL, such as a GitHub runner.
CONFLICTING_DISTROS="${NETLAB_CONFLICTING_DISTROS-openstack-lab}"

CLAB_VERSION=0.83.0
CLAB_SHA256=679bce04e29f9f96784b6415d04675bb57ab52ffac3a63277f6157ee3635b998
# shellcheck disable=SC2034  # used by the setup scripts
KERNEL_MODULES=(8021q br_netfilter bridge dummy sch_netem xt_conntrack)

die() {
    echo "netlab: $*" >&2
    exit 1
}

require_wsl_to_ourselves() {
    [ -n "$CONFLICTING_DISTROS" ] || return 0
    local running distro
    # wsl.exe prints UTF-16, so strip the null bytes and carriage returns.
    # It also reads standard input, which would swallow the rest of a piped script.
    running="$(wsl.exe --list --running --quiet 2>/dev/null </dev/null | tr -d '\0\r')" || running=""
    [ -n "$running" ] || die "couldn't list running WSL distros; is wsl.exe on your PATH?"
    for distro in $CONFLICTING_DISTROS; do
        if grep -qxF "$distro" <<<"$running"; then
            die "$distro is running. WSL distros share one network, so Docker's firewall rules would
affect it. Finish your work there, run 'wsl --shutdown' in PowerShell, then try again."
        fi
    done
}

# Docker Desktop may run at the same time, as long as this distro uses its own Docker.
require_native_docker() {
    local system
    system="$(docker info --format '{{.OperatingSystem}}' 2>/dev/null)" ||
        die "can't reach Docker. If you just ran the setup script, run 'wsl --shutdown' in PowerShell and try again."
    [[ "$system" != *"Docker Desktop"* ]] ||
        die "this is Docker Desktop. Turn off its WSL integration for this distro, because Containerlab needs Ubuntu's own Docker."
}

# Needs root.
install_containerlab() {
    if [ "$(dpkg-query -W -f='${Version}' containerlab 2>/dev/null || true)" = "$CLAB_VERSION" ]; then
        echo "==> Containerlab $CLAB_VERSION is already installed"
        return
    fi
    echo "==> Installing Containerlab $CLAB_VERSION"
    local work package
    work="$(mktemp -d)"
    # shellcheck disable=SC2064  # expand now: $work is gone by the time the trap runs
    trap "rm -rf '$work'" EXIT
    chmod 755 "$work"
    package="containerlab_${CLAB_VERSION}_linux_amd64.deb"
    curl -fsSL -o "$work/$package" \
        "https://github.com/srl-labs/containerlab/releases/download/v${CLAB_VERSION}/$package"
    echo "$CLAB_SHA256  $work/$package" | sha256sum --check --quiet || die "Containerlab download failed its checksum"
    apt-get install -y -q "$work/$package"
}
