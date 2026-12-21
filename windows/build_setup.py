"""Build the offline Windows x64 installer from the matching wheel and official runtime ZIP."""
import argparse
from email.parser import BytesParser
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import re
import subprocess
import tempfile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo


PYTHON_VERSION = '3.14.11'
PYTHON_SHA256 = '52b9775fe08eb7344068fb2ea161482cd78fdccbbe921603271cd60aaaec5964'
SOURCE = Path(__file__).resolve().parent


def write_member(archive, name, data):
    entry = ZipInfo(name, (2026, 12, 21, 0, 0, 0))
    entry.compress_type = ZIP_DEFLATED
    archive.writestr(entry, data)


def make_payload(destination, runtime, wheel, version):
    if sha256(runtime.read_bytes()).hexdigest() != PYTHON_SHA256:
        raise ValueError(f'The official Python {PYTHON_VERSION} x64 runtime digest did not match.')
    dist_info = f'vcpn-{version}.dist-info'
    with ZipFile(destination, 'x') as payload, ZipFile(runtime) as pyzip, ZipFile(wheel) as whl:
        for member in pyzip.infolist():
            if not member.is_dir():
                name = member.filename
                data = pyzip.read(member)
                if name == 'python314._pth':
                    data = b'python314.zip\n.\n../app\n'
                write_member(payload, f'runtime/{name}', data)
        metadata = BytesParser().parsebytes(whl.read(f'{dist_info}/METADATA'))
        if (metadata['Name'] != 'vcpn' or metadata['Version'] != version
                or metadata.get_all('Requires-Dist', []) and any('extra ==' not in item for item in metadata.get_all('Requires-Dist'))):
            raise ValueError('The installer requires the matching VCPN wheel without mandatory dependencies.')
        if whl.testzip() or len({name.casefold() for name in whl.namelist()}) != len(whl.namelist()):
            raise ValueError('Invalid wheel archive.')
        for member in whl.infolist():
            name = member.filename
            parts = PurePosixPath(name).parts
            if (not parts or parts[0] not in ('vcpn', dist_info) or '..' in parts
                    or '\\' in name or ':' in name or member.is_dir()):
                raise ValueError(f'Unexpected wheel member {name!r}.')
            write_member(payload, f'app/{name}', whl.read(member))
        write_member(payload, 'app/winsetup.py', (SOURCE / 'control.py').read_bytes())
        write_member(payload, 'vcpn.cmd', (SOURCE / 'vcpn.cmd').read_bytes().replace(b'@VERSION@', version.encode('ascii')))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('wheel', type=Path)
    parser.add_argument('python_zip', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    match = re.fullmatch(r'vcpn-(0\.1\.0a13\.dev\d+)-py3-none-any\.whl', args.wheel.name)
    if not match:
        parser.error('Use a matching VCPN alpha wheel.')
    version = match[1]
    output = args.output.resolve()
    if output.exists():
        parser.error('Select a new output path.')
    compiler = Path(os.environ['WINDIR']) / 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    with tempfile.TemporaryDirectory() as temp:
        work = Path(temp)
        payload = work / 'payload.zip'
        make_payload(payload, args.python_zip, args.wheel, version)
        constants = work / 'Build.cs'
        constants.write_text(f'internal static class Build {{ internal const string Version = "{version}"; }}\n', encoding='ascii')
        subprocess.run([str(compiler), '/nologo', '/target:winexe', '/platform:x64', '/optimize+',
                        '/codepage:65001', '/reference:System.IO.Compression.dll',
                        '/reference:System.IO.Compression.FileSystem.dll', '/out:' + str(output),
                        '/resource:' + str(payload) + ',payload.zip', str(SOURCE / 'Setup.cs'), str(constants)], check=True)
    print(output.name, sha256(output.read_bytes()).hexdigest())


if __name__ == '__main__':
    main()
