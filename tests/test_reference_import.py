"""Pinned imports use the destination receipt and explicit reviewed additions."""
import hashlib
import json
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TOP=Path(__file__).resolve().parents[1]
api=runpy.run_path(str(TOP/'tools/import-u30pro-reference.py'))


class Import(unittest.TestCase):
    def test_extension_is_explicit_and_loads_destination_receipt_once(self):
        with tempfile.TemporaryDirectory() as d:
            dest=Path(d)/'native';dest.mkdir();old='kernel/ums9632/drivers/soc/old.c';new='kernel/ums9632/drivers/soc/new.c'
            body=b'old source';target=dest/old;target.parent.mkdir(parents=True);target.write_bytes(body)
            record={'sha256':hashlib.sha256(body).hexdigest(),'git_blob':'a'*40,'mode':'100644'}
            receipt={'format':1,'repository':api['UPSTREAM'],'revision':api['REVISION'],'files':{old:record}}
            (dest.parent/'reference.json').write_text(json.dumps(receipt))
            entries=[old,new]+['unreviewed/%s.c'%i for i in range(500)]
            def git(source,*args):
                if args[0]=='rev-parse':return api['REVISION'].encode()
                if args[0]=='ls-tree':return b'\0'.join(('100644 blob '+('a' if n==old else 'b')*40+'\t'+n).encode() for n in entries)+b'\0'
                if args[0]=='cat-file':return b'new source'
                self.fail(args)
            with patch.dict(api['import_sources'].__globals__,git=git),patch('json.loads',wraps=json.loads) as loads:
                result=api['import_sources'](Path(d),dest,extend=True,include=[new])
                self.assertEqual(loads.call_count,1)
            self.assertEqual(set(result['files']),{old,new});self.assertEqual((dest/new).read_bytes(),b'new source')
            self.assertEqual(target.read_bytes(),body)

    def test_missing_or_retired_extensions_fail_before_writing(self):
        for name in ('../escape','kernel/ums9632/drivers/video/fbdev/x.c','kernel/ums9632/drivers/input/touchscreen/x.c','rootfs/old-flasher'):
            with self.subTest(name=name),self.assertRaises(ValueError):api['extension_names']([name])
        with self.assertRaises(ValueError):api['import_sources'](Path('/unused'),extend=True)
        with self.assertRaises(ValueError):api['import_sources'](Path('/unused'),include=['kernel/ums9632/new.c'])


if __name__=='__main__':unittest.main()
