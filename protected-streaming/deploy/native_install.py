import argparse
import sys
sys.path.insert(0, '/opt/osg-protected/controller')
from install_cores import install
if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--phase', choices=('priority','remaining','all'), default='priority')
    args = parser.parse_args()
    install('/opt/osg-protected', '/var/lib/osg-protected', '/etc/osg-protected', args.phase, native=True)
