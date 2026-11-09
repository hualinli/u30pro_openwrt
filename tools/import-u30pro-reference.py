#!/usr/bin/env python3
"""Import only reviewed U30 Pro hardware sources from an exact Git revision.

This does not copy a checkout, binaries, firmware, private inputs, old flashers,
the old LuCI application or its A/B updater. Existing local edits are not
overwritten. The manifest records the original blob and executable mode.
"""
import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import subprocess
import tempfile

TOP = Path(__file__).resolve().parents[1]
DEST = TOP / 'platforms/ums9632/native'
PREVIOUS_REVISION = '7bcb40ac769ebcdeae0fd550c7a637d3d6dae5fc'
REVISION = 'df3b44fce648105aa785204571f8ad6317a95959'
UPSTREAM = 'https://github.com/33333s/U30pro-openwrt.git'
def reviewed_names(destination=DEST):
    return set(json.loads((destination.parent/'reference.json').read_text())['files'])


def selected(name):
    # Compatibility for source-boundary audits; imports load their receipt once.
    return name in reviewed_names()


def extension_names(paths):
    result=set(paths)
    for name in result:
        path=PurePosixPath(name)
        if (not name or str(path)!=name or path.is_absolute() or '..' in path.parts or
                not name.startswith(('kernel/ums9632/','boot/')) or
                any(token in name.lower() for token in ('drm/','fbdev/','backlight','panel/','touchscreen','fgu','battery','display'))):
            raise ValueError('Extension is not an eligible reviewed hardware source: '+name)
    return result


def git(source, *args):
    return subprocess.check_output(['git', '-C', str(source), *args])


def import_sources(source, destination=DEST, revision=REVISION, extend=False, update=False, include=()):
    destination=Path(destination)
    additions=extension_names(include)
    if bool(additions) != bool(extend): raise ValueError('--extend requires explicit --include paths')
    if extend and update: raise ValueError('Extend and update must be reviewed separately')
    # Read committed blobs, never uncommitted files from the reference checkout.
    commit = git(source, 'rev-parse', revision + '^{commit}').decode().strip()
    if commit != REVISION:
        raise ValueError('Reference revision is not the reviewed U30 Pro revision')
    adaptation_path = destination.parent / 'adaptations.json'
    adaptations = json.loads(adaptation_path.read_text(encoding='utf-8')) if adaptation_path.exists() else {}
    manifest_path = destination.parent / 'reference.json'
    previous = json.loads(manifest_path.read_text(encoding='utf-8')) if manifest_path.exists() else None
    names=set(previous['files']) if previous else reviewed_names()
    names |= additions
    if extend and (not previous or previous.get('revision') != REVISION):
        raise ValueError('Extension requires a receipt at the same pinned revision')
    if update:
        if not previous or previous.get('revision') != PREVIOUS_REVISION:
            raise ValueError('Source update requires the reviewed previous revision')
        subprocess.run(['git','-C',str(source),'merge-base','--is-ancestor',PREVIOUS_REVISION,commit],check=True)
    records, pending = {}, []
    for entry in git(source, 'ls-tree', '-rz', commit).split(b'\0'):
        if not entry:
            continue
        meta, raw_name = entry.split(b'\t', 1)
        name = raw_name.decode('utf-8')
        if name not in names:
            continue
        mode, kind, blob = meta.decode().split()
        if kind != 'blob' or mode not in {'100644', '100755'}:
            raise ValueError('Unexpected non-regular reference source: ' + name)
        target = destination / name
        adapted = adaptations.get(name)
        old=previous['files'].get(name) if previous else None
        # The tree's blob identity plus our retained SHA receipt already proves
        # unchanged sources. Don't redownload hundreds of identical old blobs.
        if (update or extend) and old and blob==old['git_blob']:
            if target.is_symlink() or not target.is_file() or hashlib.sha256(target.read_bytes()).hexdigest()!=(adapted or old)['sha256']:
                raise ValueError('Local source has unrecorded edits: '+name)
            records[name]=old
            continue
        data = git(source, 'cat-file', 'blob', blob)
        if update and target.exists():
            old = previous['files'].get(name)
            if not old or target.is_symlink():
                raise ValueError('Untracked local source cannot be overwritten: '+name)
            current=target.read_bytes()
            if hashlib.sha256(current).hexdigest() != (adapted or old)['sha256']:
                raise ValueError('Local source has unrecorded edits: '+name)
            base=git(source,'cat-file','blob',old['git_blob'])
            merged=data
            if current!=base:
                if data==base:merged=current
                else:
                    with tempfile.TemporaryDirectory() as folder:
                        files=[Path(folder)/n for n in ('current','base','upstream')]
                        for f,body in zip(files,[current,base,data]):f.write_bytes(body)
                        result=subprocess.run(['git','merge-file','-p',*map(str,files)],capture_output=True)
                        if result.returncode:raise ValueError('Review source merge conflict: '+name)
                        merged=result.stdout
            if merged!=data:
                adaptations[name]={'source_sha256':hashlib.sha256(data).hexdigest(),
                    'sha256':hashlib.sha256(merged).hexdigest(),'reason':adapted['reason']}
            else:adaptations.pop(name,None)
            pending.append((target,merged,mode))
            records[name]={'sha256':hashlib.sha256(data).hexdigest(),'git_blob':blob,'mode':mode}
            continue
        keep_local = (adapted and adapted.get('source_sha256') == hashlib.sha256(data).hexdigest()
                      and adapted.get('reason') and target.is_file()
                      and hashlib.sha256(target.read_bytes()).hexdigest() == adapted.get('sha256'))
        if target.is_symlink() or target.exists() and target.read_bytes() != data and not keep_local:
            raise ValueError('Refusing to overwrite a local adaptation: ' + name)
        pending.append((target, data, mode))
        records[name] = {'sha256': hashlib.sha256(data).hexdigest(),
                         'git_blob': blob, 'mode': mode}
    if names-set(records): raise ValueError('Reviewed paths missing from pinned tree: '+', '.join(sorted(names-set(records))))
    if not records:
        raise ValueError('No reviewed hardware sources found')
    manifest = {'format': 1, 'repository': UPSTREAM, 'revision': commit,
                'files': records}
    if manifest_path.exists():
        if previous != manifest and not update and not (extend and previous.get('revision') == commit and
                all(records.get(name) == record for name, record in previous['files'].items())):
            raise ValueError('Reference manifest differs; review the source update explicitly')
    for target, data, mode in pending:
        target.parent.mkdir(parents=True, exist_ok=True)
        if update or not target.exists():
            target.write_bytes(data)
            target.chmod(0o755 if mode == '100755' else 0o644)
    manifest_path.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    if update:adaptation_path.write_text(json.dumps(adaptations,indent=2)+'\n',encoding='utf-8')
    return manifest


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--extend', action='store_true', help='add newly reviewed source paths at the same pinned revision')
    parser.add_argument('--include',action='append',default=[],help='exact additional source path reviewed for --extend (repeatable)')
    parser.add_argument('--update',action='store_true',help='advance reviewed hardware sources and merge recorded local adaptations')
    args = parser.parse_args()
    result = import_sources(args.source, extend=args.extend,update=args.update,include=args.include)
    print(f"Imported {len(result['files'])} reviewed sources at {result['revision']}")
