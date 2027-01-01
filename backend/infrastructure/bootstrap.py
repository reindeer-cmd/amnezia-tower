"""Fresh-server bootstrap: package index, base dependencies and Docker.

Newly created VPS instances often run cloud-init or unattended-upgrades in the
background, so apt/dpkg locks can still be held when provisioning starts.
This bootstrap waits for those locks, refreshes package metadata, installs
base tools (python3, iptables, procps, curl, CA certificates) and Docker, then
verifies the Docker daemon is actually usable before service installers run.
"""
from __future__ import annotations

from typing import Any

from . import core as _core


BOOTSTRAP_SCRIPT = r'''
set -u
export DEBIAN_FRONTEND=noninteractive
export NEEDRESTART_MODE=a

wait_for_apt() {
  if command -v cloud-init >/dev/null 2>&1; then
    timeout 120 cloud-init status --wait >/dev/null 2>&1 || true
  fi
  local i=0
  while [ "$i" -lt 120 ]; do
    local busy=0
    if command -v fuser >/dev/null 2>&1; then
      if $SUDO fuser /var/lib/dpkg/lock-frontend /var/lib/dpkg/lock \
        /var/cache/apt/archives/lock /var/lib/apt/lists/lock >/dev/null 2>&1; then
        busy=1
      fi
    elif command -v pgrep >/dev/null 2>&1; then
      if pgrep -x apt-get >/dev/null 2>&1 || pgrep -x apt >/dev/null 2>&1 \
        || pgrep -x dpkg >/dev/null 2>&1 || pgrep -x unattended-upgr >/dev/null 2>&1; then
        busy=1
      fi
    fi
    [ "$busy" = "0" ] && return 0
    sleep 2
    i=$((i + 1))
  done
  return 0
}

apt_run() {
  local attempt=0
  while [ "$attempt" -lt 3 ]; do
    attempt=$((attempt + 1))
    if $SUDO env DEBIAN_FRONTEND=noninteractive NEEDRESTART_MODE=a apt-get \
      -o DPkg::Lock::Timeout=300 -o Acquire::Retries=3 \
      -o Dpkg::Options::=--force-confdef -o Dpkg::Options::=--force-confold \
      "$@" >/tmp/amnezia-bootstrap-apt.log 2>&1; then
      return 0
    fi
    if grep -qiE 'Could not get lock|Unable to acquire the dpkg frontend lock|dpkg was interrupted|Please run .dpkg --configure' \
      /tmp/amnezia-bootstrap-apt.log; then
      $SUDO dpkg --configure -a >/dev/null 2>&1 || true
      wait_for_apt
      sleep 3
      continue
    fi
    cat /tmp/amnezia-bootstrap-apt.log >&2
    return 1
  done
  cat /tmp/amnezia-bootstrap-apt.log >&2
  return 1
}

install_dependencies() {
  if command -v apt-get >/dev/null 2>&1; then
    wait_for_apt
    apt_run update -y || return 1
    $SUDO dpkg --configure -a >/dev/null 2>&1 || true
    apt_run install -y --no-install-recommends \
      ca-certificates curl gnupg iproute2 iptables procps python3 || return 1
    if ! command -v docker >/dev/null 2>&1; then
      apt_run install -y --no-install-recommends docker.io || return 1
    fi
  elif command -v dnf >/dev/null 2>&1; then
    $SUDO dnf install -y ca-certificates curl iptables procps-ng python3 || return 1
    if ! command -v docker >/dev/null 2>&1; then
      $SUDO dnf install -y docker || return 1
    fi
  elif command -v yum >/dev/null 2>&1; then
    $SUDO yum install -y ca-certificates curl iptables procps-ng python3 || return 1
    if ! command -v docker >/dev/null 2>&1; then
      $SUDO yum install -y docker || return 1
    fi
  elif command -v pacman >/dev/null 2>&1; then
    $SUDO pacman -Sy --noconfirm --needed \
      ca-certificates curl iproute2 iptables procps-ng python || return 1
    if ! command -v docker >/dev/null 2>&1; then
      $SUDO pacman -S --noconfirm --needed docker || return 1
    fi
  elif command -v zypper >/dev/null 2>&1; then
    $SUDO zypper --non-interactive --gpg-auto-import-keys refresh || return 1
    $SUDO zypper --non-interactive install ca-certificates curl iptables procps python3 || return 1
    if ! command -v docker >/dev/null 2>&1; then
      $SUDO zypper --non-interactive install docker || return 1
    fi
  else
    echo "Unsupported package manager: cannot install Docker and server dependencies" >&2
    return 2
  fi
}

NEED_INSTALL=0
command -v docker >/dev/null 2>&1 || NEED_INSTALL=1
command -v python3 >/dev/null 2>&1 || NEED_INSTALL=1
command -v iptables >/dev/null 2>&1 || NEED_INSTALL=1
if [ "$NEED_INSTALL" = "1" ]; then
  install_dependencies || { echo "Failed to install server packages/Docker" >&2; exit 1; }
fi

if command -v docker >/dev/null 2>&1; then
  if command -v systemctl >/dev/null 2>&1; then
    $SUDO systemctl enable --now docker >/dev/null 2>&1 \
      || $SUDO systemctl enable docker >/dev/null 2>&1 || true
    $SUDO systemctl start docker >/dev/null 2>&1 || true
  elif command -v service >/dev/null 2>&1; then
    $SUDO service docker start >/dev/null 2>&1 || true
  fi
  i=0
  while [ "$i" -lt 45 ]; do
    $SUDO docker version >/dev/null 2>&1 && break
    sleep 2
    i=$((i + 1))
  done
fi

if ! command -v docker >/dev/null 2>&1; then
  echo "Docker installation failed: docker command not found" >&2
  exit 2
fi
if ! $SUDO docker version >/dev/null 2>&1; then
  echo "Docker daemon is not running after installation" >&2
  exit 3
fi
$SUDO sysctl -w net.ipv4.ip_forward=1 >/dev/null 2>&1 || true
$SUDO sh -c 'echo net.ipv4.ip_forward=1 > /etc/sysctl.d/99-amnezia-dashboard.conf' 2>/dev/null || true
$SUDO modprobe ip_tables >/dev/null 2>&1 || true
echo "::BOOTSTRAP_READY::"
'''


def ensure_docker_script() -> str:
    return BOOTSTRAP_SCRIPT


def ensure_docker(server: dict[str, Any], timeout: int = 780) -> str:
    """Prepare a fresh server and make sure Docker is installed and running."""
    script = (
        _core._header().format(container=_core._sh_quote("amnezia-bootstrap"))
        + BOOTSTRAP_SCRIPT
    )
    return _core._run_ssh(server, script, timeout=timeout)
