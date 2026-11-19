# SPDX-License-Identifier: MIT
import re

MAC = re.compile(r'^[0-9A-F]{2}(?::[0-9A-F]{2}){5}$')

class Invalid(ValueError):
    pass

def text(value, limit=256):
    if not isinstance(value, str) or len(value) > limit or any(ord(c) < 32 for c in value):
        raise Invalid('invalid_text')
    return value

def boolean(value):
    if type(value) is not bool:
        raise Invalid('invalid_boolean')
    return value

def address(value):
    value = text(value, 17).upper()
    if not MAC.fullmatch(value):
        raise Invalid('invalid_bluetooth_address')
    return value

def plain(value):
    if hasattr(value, 'signature') and hasattr(value, 'value'):
        return plain(value.value)
    if isinstance(value, (bytes, bytearray)):
        return value.hex()
    if isinstance(value, dict):
        return {str(k): plain(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [plain(v) for v in value]
    return value
