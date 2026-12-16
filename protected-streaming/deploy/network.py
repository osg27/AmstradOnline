"""Install only this feature's bridge/egress rules, before enabling admission."""
import ipaddress
import json
from pathlib import Path
import subprocess
import sys
import socket


def run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True)


def configure(config_root):
    state = json.loads((Path(config_root) / 'managed.json').read_text())
    subnet = state.get('network_cidr', '172.31.240.0/28')
    net = ipaddress.ip_network(subnet)
    if not net.is_private or net.version != 4 or net.prefixlen != 28:
        raise ValueError('Invalid managed network')
    relay = str(net.network_address + 2)
    existing = run('docker', 'network', 'inspect', 'osg-protected-media', check=False)
    if existing.returncode:
        run('docker', 'network', 'create', '--driver', 'bridge', '--subnet', subnet,
            '--opt', 'com.docker.network.bridge.name=br-osgprotected', 'osg-protected-media')
    else:
        info = json.loads(existing.stdout)[0]
        if (info['IPAM']['Config'][0]['Subnet'] != subnet or info.get('EnableIPv6')
            or info['Options'].get('com.docker.network.bridge.name') != 'br-osgprotected'):
            raise ValueError('Existing protected network differs from managed configuration')
    # Build the new chain disconnected, with a default DROP before any ACCEPT.
    # Never flush the currently connected chain and momentarily open egress.
    chain = 'OSG-STREAM-EGRESS'
    run('iptables', '-N', chain, check=False)
    run('iptables', '-C', 'DOCKER-USER', '-i', 'br-osgprotected', '-j', chain, check=False)
    rules = [f'*filter', f':{chain} - [0:0]', f'-F {chain}',
             f'-A {chain} -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
             f'-A {chain} -d {relay} -p udp --dport 3478 -j ACCEPT']
    if not state.get('managed_turn', True):
        port = int(state['turn_port'])
        if not 1 <= port <= 65535:
            raise ValueError('Invalid TURN port')
        addresses = {row[4][0] for row in socket.getaddrinfo(state['turn_host'], port, socket.AF_INET)}
        for address in addresses:
            if not ipaddress.ip_address(address).is_global:
                raise ValueError('External TURN must have a public IPv4 address')
            for protocol in ('udp', 'tcp'):
                rules.append(f'-A {chain} -d {address} -p {protocol} --dport {port} -j ACCEPT')
    # The TURN relay is the only member permitted public egress. It cannot relay
    # into localhost, metadata, RFC1918, multicast or other private services.
    for cidr in ('0.0.0.0/8', '10.0.0.0/8', '100.64.0.0/10', '127.0.0.0/8',
                 '169.254.0.0/16', '172.16.0.0/12', '192.168.0.0/16', '224.0.0.0/4', '240.0.0.0/4'):
        rules.append(f'-A {chain} -s {relay} -d {cidr} -j DROP')
    rules += [f'-A {chain} -s {relay} -p udp -j ACCEPT', f'-A {chain} -j DROP', 'COMMIT', '']
    subprocess.run(['iptables-restore', '--noflush'], input='\n'.join(rules), text=True, check=True)
    if run('iptables', '-C', 'DOCKER-USER', '-i', 'br-osgprotected', '-j', chain, check=False).returncode:
        run('iptables', '-I', 'DOCKER-USER', '1', '-i', 'br-osgprotected', '-j', chain)
    assert run('iptables', '-C', chain, '-j', 'DROP').returncode == 0
    assert run('iptables', '-C', 'DOCKER-USER', '-i', 'br-osgprotected', '-j', chain).returncode == 0
    print('Protected media bridge and deny-by-default egress policy installed')


if __name__ == '__main__':
    configure(sys.argv[1])
