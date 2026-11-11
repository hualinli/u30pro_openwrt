#!/usr/bin/env python3
"""Apply/verify the reviewed stdio and private download-input lpac patches."""
from pathlib import Path
import subprocess
import sys


def patch(root, verify=False):
    root = Path(root)
    if not verify:
        subprocess.run(['patch', '--batch', '--fuzz=0', '-p1', '-i',
                        str(Path(__file__).with_name('lpac-stdio.patch'))], cwd=root, check=True)
        return patch(root, True)
    text = (root/'driver/apdu/stdio.c').read_text()
    for expr in ('json_request("connect", NULL, 0)', 'json_request("logic_channel_open", aid, aid_len)',
                 'json_request("transmit", tx, tx_len)'):
        if 'if ('+expr+') {' in text or text.count('if (!'+expr+') {') != 1:
            raise ValueError('lpac stdio patch was not preserved: '+expr)
    old = '''    free(*data);
    if (data) {
        *data = NULL;
    }'''
    new = '''    if (data) {
        free(*data);
        *data = NULL;
    }'''
    if old in text or text.count(new) != 1:
        raise ValueError('lpac stdio cleanup patch was not preserved')
    download = (root/'src/applet/profile/download.c').read_text()
    for marker in ('download_credentials', '            confirmation_code = NULL;', 'int stdin_codes = 0;', "case 'S':", 'char input[16384];',
                   'cJSON_GetObjectItemCaseSensitive(codes, "activation")',
                   'cJSON_GetObjectItemCaseSensitive(codes, "confirmation")'):
        if download.count(marker) != 1:
            raise ValueError('lpac stdin credential patch was not preserved: '+marker)


if __name__ == '__main__':
    patch(sys.argv[-1], '--verify' in sys.argv[1:])
