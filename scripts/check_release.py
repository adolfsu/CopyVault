"""Check the staged source and nested Windows release payloads before publication."""
import io
import lzma
import os
from pathlib import Path
import re
import subprocess
import zipfile

ROOT = Path(__file__).resolve().parents[1]


def inspect(name, data):
    text = data.replace(b'\0', b'').lower()
    paths = [str(ROOT), str(Path.home()), os.getenv('PRIVATE_RELEASE_MARKER', '')]
    markers = [path.lower().encode() for path in paths if path]
    if any(marker.replace(b'\\', b'/') in text.replace(b'\\', b'/') for marker in markers):
        raise ValueError(f'Private build marker in {name}')
    if re.search(rb'-----begin (?:rsa |openssh |ec )?private key-----|github_pat_[a-z0-9_]{30,}', text):
        raise ValueError(f'Private material in {name}')
    if name.endswith('.zip'):
        with zipfile.ZipFile(io.BytesIO(data)) as archive:
            for item in archive.namelist():
                inspect(item, archive.read(item))
    if name.endswith('-setup.exe'):
        offset = data.index(b'NullsoftInst') + 20
        if data[offset] != 93:
            raise ValueError('Unexpected NSIS compression')
        filters = [{'id': lzma.FILTER_LZMA1, 'dict_size': 2**25}]
        payload = lzma.LZMADecompressor(format=lzma.FORMAT_RAW, filters=filters).decompress(data[offset + 5:])
        if len(payload) < 1_000_000 or b'MZ' not in payload:
            raise ValueError('Missing installer payload')
        inspect('NSIS payload', payload)


def check_release(folder):
    tracked = subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')
    for name in filter(None, tracked):
        if Path(name).suffix.lower() in {'.db', '.sqlite', '.sqlite3', '.key', '.pfx', '.env', '.pem'}:
            raise ValueError('Unexpected tracked private file')
        inspect(name, (ROOT / name).read_bytes())
    for path in folder.iterdir():
        inspect(path.name, path.read_bytes())
    print('Release privacy checks passed')

