# Shared by setup-wsl.sh and lab.sh. Source this file, don't run it.

# WSL distros that can't run at the same time as this lab, separated by spaces.
CONFLICTING_DISTROS="${NETLAB_CONFLICTING_DISTROS:-openstack-lab}"

die() {
    echo "netlab: $*" >&2
    exit 1
}

require_wsl_to_ourselves() {
    local running distro
    # wsl.exe prints UTF-16, so strip the null bytes and carriage returns.
    # It also reads standard input, which would swallow the rest of a piped script.
    running="$(wsl.exe --list --running --quiet 2>/dev/null </dev/null | tr -d '\0\r')" || running=""
    [ -n "$running" ] || die "couldn't list running WSL distros; is wsl.exe on your PATH?"
    if grep -qxF docker-desktop <<<"$running"; then
        die "Docker Desktop is running, but Containerlab needs Ubuntu's own Docker. In Docker Desktop, turn off
Settings > Resources > WSL integration for this distro, quit Docker Desktop, then try again."
    fi
    for distro in $CONFLICTING_DISTROS; do
        if grep -qxF "$distro" <<<"$running"; then
            die "$distro is running. WSL distros share one network, so Docker's firewall rules would
affect it. Finish your work there, run 'wsl --shutdown' in PowerShell, then try again."
        fi
    done
}

require_native_docker() {
    local system
    system="$(docker info --format '{{.OperatingSystem}}' 2>/dev/null)" ||
        die "can't reach Docker. If you just ran the setup script, run 'wsl --shutdown' in PowerShell and try again."
    [[ "$system" != *"Docker Desktop"* ]] ||
        die "this is Docker Desktop. Turn off its WSL integration for this distro, because Containerlab needs Ubuntu's own Docker."
}
