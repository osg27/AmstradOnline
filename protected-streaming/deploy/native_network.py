"""Dedicated native network namespace; no Docker chains or daemon required."""
import ipaddress
import json
from pathlib import Path
import pwd
import subprocess


def run(*args, check=True):
    return subprocess.run(args, check=check, capture_output=True, text=True)


def configure(config='/etc/osg-protected'):
    state = json.loads((Path(config) / 'managed.json').read_text())
    net = ipaddress.ip_network(state['network_cidr'])
    host, relay = str(net.network_address + 1), str(net.network_address + 2)
    if net.version != 4 or net.prefixlen != 28 or not net.is_private:
        raise ValueError('Invalid private subnet')
    namespaces = run('ip', 'netns', 'list').stdout.splitlines()
    if not any(line.split()[0] == 'osg-protected' for line in namespaces if line.split()):
        run('ip', 'netns', 'add', 'osg-protected')
    if run('ip', 'link', 'show', 'osg-stream-host', check=False).returncode:
        run('ip', 'link', 'add', 'osg-stream-host', 'type', 'veth', 'peer', 'name', 'osg-stream-peer')
        run('ip', 'link', 'set', 'osg-stream-peer', 'netns', 'osg-protected')
    run('ip', 'addr', 'replace', host + '/28', 'dev', 'osg-stream-host')
    run('ip', 'link', 'set', 'osg-stream-host', 'up')
    ns = ['ip', 'netns', 'exec', 'osg-protected']
    def inside(*args): return run(*ns, *args)
    inside('ip', 'addr', 'replace', relay + '/28', 'dev', 'osg-stream-peer')
    inside('ip', 'link', 'set', 'osg-stream-peer', 'up')
    inside('ip', 'link', 'set', 'lo', 'up')
    inside('ip', 'route', 'replace', 'default', 'via', host)
    inside('sysctl', '-qw', 'net.ipv6.conf.all.disable_ipv6=1')
    uid = pwd.getpwnam('osg-relay').pw_uid
    # Root health checks and media can only reach TURN control. Only the relay
    # account can send public UDP, and it cannot access host/private services.
    rules = ['*filter', ':INPUT DROP [0:0]', ':FORWARD DROP [0:0]', ':OUTPUT DROP [0:0]',
             '-A INPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
             '-A INPUT -i lo -p udp --dport 3478 -j ACCEPT',
             '-A INPUT -i lo -p tcp --dport 3478 -j ACCEPT',
             '-A INPUT -p udp --dport 49160:49179 -j ACCEPT',
             '-A OUTPUT -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
             '-A OUTPUT -d 127.0.0.1 -p udp --dport 3478 -j ACCEPT',
             '-A OUTPUT -d 127.0.0.1 -p tcp --dport 3478 -j ACCEPT']
    for cidr in ('0.0.0.0/8','10.0.0.0/8','100.64.0.0/10','127.0.0.0/8','169.254.0.0/16',
                 '172.16.0.0/12','192.168.0.0/16','224.0.0.0/4','240.0.0.0/4'):
        rules.append('-A OUTPUT -d ' + cidr + ' -j DROP')
    rules += [f'-A OUTPUT -m owner --uid-owner {uid} -p udp -j ACCEPT', 'COMMIT', '']
    subprocess.run([*ns, 'iptables-restore'], input='\n'.join(rules), text=True, check=True)
    run('sysctl', '-qw', 'net.ipv4.ip_forward=1')
    # Touch only feature-owned host chains. Atomic replace makes reruns safe.
    tables = {'filter': ['OSG-NATIVE-FWD'], 'nat': ['OSG-NATIVE-IN', 'OSG-NATIVE-OUT']}
    for table, chains in tables.items():
        for chain in chains: run('iptables', '-t', table, '-N', chain, check=False)
    host_rules = ['*filter', ':OSG-NATIVE-FWD - [0:0]', '-F OSG-NATIVE-FWD',
                  '-A OSG-NATIVE-FWD -m conntrack --ctstate ESTABLISHED,RELATED -j ACCEPT',
                  f'-A OSG-NATIVE-FWD -o osg-stream-host -d {relay} -p udp --dport 49160:49179 -j ACCEPT',
                  '-A OSG-NATIVE-FWD -i osg-stream-host -p udp -j ACCEPT',
                  '-A OSG-NATIVE-FWD -j DROP', 'COMMIT', '*nat',
                  ':OSG-NATIVE-IN - [0:0]', ':OSG-NATIVE-OUT - [0:0]',
                  '-F OSG-NATIVE-IN', '-F OSG-NATIVE-OUT',
                  f'-A OSG-NATIVE-IN -p udp --dport 49160:49179 -j DNAT --to-destination {relay}',
                  f'-A OSG-NATIVE-OUT -s {net} ! -o osg-stream-host -j MASQUERADE', 'COMMIT', '']
    subprocess.run(['iptables-restore', '--noflush'], input='\n'.join(host_rules), text=True, check=True)
    for table, chain, match, target in (
        ('filter','FORWARD',['-i','osg-stream-host'],'OSG-NATIVE-FWD'),
        ('filter','FORWARD',['-o','osg-stream-host'],'OSG-NATIVE-FWD'),
        ('nat','PREROUTING',['-m','addrtype','--dst-type','LOCAL'],'OSG-NATIVE-IN'),
        ('nat','POSTROUTING',[],'OSG-NATIVE-OUT')):
        if run('iptables','-t',table,'-C',chain,*match,'-j',target,check=False).returncode:
            run('iptables','-t',table,'-I',chain,'1',*match,'-j',target)
    print('Native media namespace and restricted relay routing ready')


if __name__ == '__main__': configure()
