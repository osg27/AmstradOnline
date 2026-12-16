#!/usr/bin/env bash
# Exercise the production daemon check with mocked host commands, without apt.
set -euo pipefail
root="$(cd "$(dirname "$0")/../.." && pwd)"
block="$(sed -n '/^# A Docker client/,/^docker info --format/{ /^docker info --format/!p; }' "$root/scripts/setup-protected-streaming.sh")"
for initial_state in not-found loaded; do
  (
    unit_state="$initial_state"
    installed=0
    started=0
    systemctl() {
      if [ "$1" = show ]; then printf '%s\n' "$unit_state"; fi
      if [ "$1" = enable ]; then
        [ "$unit_state" = loaded ] || return 1
        started=1
      fi
    }
    dpkg-query() { return 1; }
    apt-get() {
      [[ "$*" == *docker.io* ]] || return 1
      installed=$((installed + 1))
      unit_state=loaded
    }
    docker() { [ "$started" = 1 ]; }
    export DOCKER_CONTEXT=wrong-remote-context
    eval "$block"
    [ "$DOCKER_HOST" = unix:///var/run/docker.sock ]
    [ -z "${DOCKER_CONTEXT:-}" ]
    if [ "$initial_state" = not-found ]; then [ "$installed" = 1 ]; else [ "$installed" = 0 ]; fi
  )
done
echo 'PASS missing daemon installation, existing daemon preservation, local engine selection'
