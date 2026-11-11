#!/usr/bin/env python3
"""Build lpac using the same pinned SDK/cache as iwinfo; never clone OpenWrt."""
import hashlib
import os
from pathlib import Path
import re
import runpy
import shutil
import subprocess
import sys
import tempfile

TOP=Path(__file__).resolve().parents[1]


def build(output):
    if os.environ.get('U30PRO_BUILD_LOCKED')!='1':raise ValueError('Use tools/build-release.py run')
    settings=runpy.run_path(str(TOP/'tools/build-settings.py'))
    _,work,layout=settings['settings']()
    output=Path(output).resolve()
    if output != Path(layout['lpac_apks']).resolve():raise ValueError('Select the registered lpac artifact directory')
    state=runpy.run_path(str(TOP/'openwrt/lpac-state.py'))
    if (output/'build-id').is_file():
        try:
            state['inspect'](output);print('eUICC lpac: verified APK cache');return
        except (ValueError,OSError):pass
    sdk_info=runpy.run_path(str(TOP/'tools/u30pro-iwinfo.py'))
    cache=work/'cache/openwrt-sdk-25.12.5';cache.mkdir(parents=True,exist_ok=True)
    sdk=cache/sdk_info['SDK_NAME'];ready=cache/'sdk-extracted.sha256'
    bootstrap=runpy.run_path(str(TOP/'tools/u30pro-bootstrap.py'))
    archive=bootstrap['fetch']({'url':'https://downloads.openwrt.org/releases/25.12.5/targets/armsr/armv8/'+sdk_info['SDK_NAME']+'.tar.zst','sha256':sdk_info['SDK_SHA']},cache/'sdk.tar.zst')
    if sdk.exists() and not ready.is_file():raise ValueError('Incomplete shared SDK extraction; inspect '+str(sdk))
    if not sdk.exists():
        subprocess.run(['tar','--zstd','-xf',str(archive),'-C',str(cache)],check=True)
        ready.write_text(sdk_info['SDK_SHA']+'\n')
    if ready.read_text().strip()!=sdk_info['SDK_SHA']:raise ValueError('Shared SDK receipt differs')
    env=dict(os.environ,FORCE_UNSAFE_CONFIGURE='1',SOURCE_DATE_EPOCH='1768348800')
    def call(*args):subprocess.run(list(map(str,args)),cwd=sdk,env=env,check=True)
    recipe=sdk/'feeds/packages/utils/lpac'
    if not (recipe/'Makefile').is_file():call('./scripts/feeds','update','packages')
    content=(recipe/'Makefile').read_text()
    if 'PKG_VERSION:=2.3.0\n' not in content or 'PKG_HASH:=661dffbd1e9e5732dab4a0bb0a9837d4906c8c66bd748bda262fe3e8d3e420f6\n' not in content:
        raise ValueError('Shared SDK lpac recipe differs from reviewed 2.3.0')
    call('./scripts/feeds','install','-p','packages','lpac')
    content,count=re.subn(r'^PKG_RELEASE:=.*$', 'PKG_RELEASE:=1002',content,flags=re.M)
    if count!=1:raise ValueError('Unknown lpac recipe release')
    (recipe/'Makefile').write_text(content)
    (recipe/'patches').mkdir(exist_ok=True)
    shutil.copyfile(TOP/'openwrt/lpac-stdio.patch',recipe/'patches/900-unisoc-stdio.patch')
    # Preserve the existing shared SDK config and only select this package.
    config=sdk/'.config';saved=config.read_bytes() if config.exists() else None
    try:
        config.write_text('CONFIG_ALL=n\nCONFIG_ALL_NONSHARED=n\nCONFIG_ALL_KMODS=n\nCONFIG_BUILDBOT=n\nCONFIG_SIGNED_PACKAGES=n\nCONFIG_PACKAGE_lpac=m\n# CONFIG_LPAC_WITH_PCSC is not set\n# CONFIG_LPAC_WITH_AT is not set\n# CONFIG_LPAC_WITH_UQMI is not set\n# CONFIG_LPAC_WITH_MBIM is not set\n')
        call('make','defconfig');call('make','package/feeds/packages/lpac/clean')
        call('make','CONFIG_AUTOREMOVE=','package/feeds/packages/lpac/prepare','V=s')
        sources=list((sdk/'build_dir').glob('target-*/lpac-2.3.0'))
        if len(sources)!=1:raise ValueError('Expected one prepared lpac source')
        call(sys.executable,TOP/'openwrt/patch-lpac.py','--verify',sources[0])
        call('make','-j4','CONFIG_AUTOREMOVE=','package/feeds/packages/lpac/compile','V=s')
        call(sys.executable,TOP/'openwrt/patch-lpac.py','--verify',sources[0])
        packages=list((sdk/'bin').rglob('lpac-2.3.0-r1002.apk'))
        if len(packages)!=1:raise ValueError('Expected one patched lpac APK')
        output.mkdir(parents=True,exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='.lpac-',dir=output) as temp:
            staged=Path(temp)/packages[0].name;shutil.copyfile(packages[0],staged)
            digest=hashlib.sha256(staged.read_bytes()).hexdigest()
            staged.replace(output/staged.name)
            (output/'SHA256SUMS').write_text(digest+'  ./'+staged.name+'\n')
            (output/'source-info').write_text('OpenWrt 25.12.5 SDK / lpac 2.3.0-r1002; reviewed stdio patch\n')
            (output/'build-id.new').write_text(state['fingerprint']()+'\n')
            (output/'build-id.new').replace(output/'build-id')
        state['inspect'](output)
    finally:
        if saved is None:config.unlink(missing_ok=True)
        else:config.write_bytes(saved)


if __name__=='__main__':build(sys.argv[1])
