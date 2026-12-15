#!/usr/bin/env bash
# Operator-run host setup, never called by the ordinary deploy script.
set -euo pipefail
: "${PROTECTED_TURN_IP:?Set the public IPv4 address of your approved TURN relay}"
python3 - "$PROTECTED_TURN_IP" <<'PY'
import ipaddress,sys
assert ipaddress.ip_address(sys.argv[1]).version == 4
assert ipaddress.ip_address(sys.argv[1]).is_global, 'A public relay IP is required'
PY
if ! docker network inspect osg-protected-media >/dev/null 2>&1; then
  docker network create --driver bridge --subnet 172.31.240.0/28 \
    --opt com.docker.network.bridge.name=br-osgprotected osg-protected-media >/dev/null
fi
bridge="$(docker network inspect -f '{{index .Options "com.docker.network.bridge.name"}}' osg-protected-media)"
[ "$bridge" = br-osgprotected ] || { echo 'Unexpected existing network; refusing to change it'; exit 1; }
# Configure before enabling playback; existing site rules remain intact.
# IPv6 is not enabled for this network.
iptables -N OSG-PROTECTED-EGRESS 2>/dev/null || true
iptables -F OSG-PROTECTED-EGRESS
iptables -A OSG-PROTECTED-EGRESS -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT
iptables -A OSG-PROTECTED-EGRESS -d "$PROTECTED_TURN_IP" -p udp --dport 3478 -j ACCEPT
iptables -A OSG-PROTECTED-EGRESS -d "$PROTECTED_TURN_IP" -p tcp -m multiport --dports 3478,5349 -j ACCEPT
iptables -A OSG-PROTECTED-EGRESS -j DROP
iptables -C DOCKER-USER -i br-osgprotected -j OSG-PROTECTED-EGRESS 2>/dev/null || \
  iptables -I DOCKER-USER 1 -i br-osgprotected -j OSG-PROTECTED-EGRESS
echo 'Media egress restricted to the approved TURN relay. Verify and persist these rules before enabling playback.'
