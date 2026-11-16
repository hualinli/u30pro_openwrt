#!/usr/bin/env python3
"""Isolated real OpenWrt filter/RPC fixtures; no modem or network recipient."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys

TOP = Path(__file__).resolve().parents[2]
APP = TOP/'openwrt/luci-app-mu300'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,help='Verify the installed library in a prepared product root')
    parser.add_argument('--image',default=os.environ.get('FLOW_TEST_IMAGE','u30pro-rootfs:25.12.5'))
    args=parser.parse_args()
    source=APP/'root/usr/libexec/unisoc-modem'
    library=args.root.resolve()/'usr/libexec/unisoc-modem' if args.root else source
    pool=args.root.resolve()/'opt/mu300/lib/sms-pool.sh' if args.root else TOP/'rootfs/overlay/opt/mu300/lib/sms-pool.sh'
    for name in ('sms-forward','forward-filter.uc','forward-template.uc','forward-answer.uc'):
        if not (library/name).is_file():raise ValueError('Missing product forwarding input: '+str(library/name))
        if (library/name).read_bytes() != (source/name).read_bytes():raise ValueError('Stale prepared product input: '+name)
    mounts=['-v',f'{TOP}:{TOP}:ro']
    if args.root:mounts+=['-v',f'{library}:{source}:ro','-v',f'{pool}:{TOP}/rootfs/overlay/opt/mu300/lib/sms-pool.sh:ro']
    cid=subprocess.check_output(['docker','run','-d','--rm','--network','none','--platform','linux/arm64',*mounts,
        '-e',f'MU300_SMS_POOL_LIB={TOP}/rootfs/overlay/opt/mu300/lib/sms-pool.sh',
        '--entrypoint','/bin/sh',args.image,'-c','tail -f /dev/null'],text=True).strip()
    try:
        command=['docker','exec','-i',cid]
        env=dict(os.environ,FORWARD_UCODE_COMMAND=json.dumps(command+['ucode']),
                 FORWARD_FILTER_LIBRARIES=json.dumps([str(APP)]))
        subprocess.run([sys.executable,str(TOP/'openwrt/tests/forward-regex.py')],env=env,check=True)
        for fixture in ('openwrt/tests/forward-regex-fixture.sh','tests/forward_profiles_fixture.sh'):
            subprocess.run(command+['sh',str(TOP/fixture),str(source/'sms-forward')],check=True)
    finally:
        subprocess.run(['docker','rm','-f',cid],check=True,stdout=subprocess.DEVNULL)
    print('PASS F50 forwarding library, migrated literal policy, scoped event delivery and prior profile regression')


if __name__=='__main__':main()
