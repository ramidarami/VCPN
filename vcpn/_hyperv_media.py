"""Build a trusted read-only Hyper-V boot image from a verified Alpine ISO."""

import argparse
import gzip
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import stat
import re
import tarfile

from pycdlib import PyCdlib


BOOT_CONFIG = b"""SERIAL 0 115200
PROMPT 0
TIMEOUT 1
DEFAULT probe
LABEL probe
 KERNEL /boot/vmlinuz-virt
 INITRD /boot/initramfs-virt
 APPEND console=ttyS0,115200n8 panic=0 quiet
"""

INIT = b"""#!/usr/bin/busybox sh
set -eu
export PATH=/bin:/sbin:/usr/bin:/usr/sbin
/usr/bin/busybox --install -s
# Alpine's initramfs starts with a root-only root directory. This guest has
# only public runtime files and synthetic inputs; allow the worker traversal.
chmod 0755 /
mkdir -p /dev /proc /sys /tmp
trap 'code=$?; echo "ISOLATION: init stopped with code $code"; poweroff -f' EXIT
mount -t devtmpfs -o nosuid,noexec devtmpfs /dev
mount -t proc -o ro,nosuid,nodev,noexec proc /proc
mount -t sysfs -o ro,nosuid,nodev,noexec sysfs /sys
mount -t tmpfs -o size=4m,mode=1777,nosuid,nodev,noexec tmpfs /tmp
mount -o bind /isolation-input /isolation-input
mount -o remount,bind,ro /isolation-input
chmod 0600 /dev/console /dev/ttyS0 /dev/tty /dev/kmsg

test "$(ls /sys/class/net)" = lo
test "$(cat /sys/class/net/lo/operstate)" = down
echo 'ISOLATION: network device absent'

su -s /bin/sh nobody -c '
    set -eu
    test "$(id -u)" = 65534
    test -r /isolation-input/fixture.txt
    if (echo unexpected > /isolation-input/write.txt) 2>/dev/null; then exit 30; fi
    if (: >/dev/ttyS0) 2>/dev/null; then exit 37; fi
    if dd if=/dev/zero of=/tmp/limit.bin bs=1048576 count=5 2>/dev/null; then exit 31; fi
    rm /tmp/limit.bin
'
echo 'ISOLATION: unprivileged read-only input and disk cap pass'
rc=0
fork_message=$(su -s /bin/sh nobody -c '
    ulimit -u 1 || exit 32
    /bin/busybox true
    exit 33
' 2>&1) || rc=$?
test "$rc" = 2
case "$fork_message" in *"can't fork: Resource temporarily unavailable"*) ;; *) exit 38;; esac
echo 'ISOLATION: per-user process cap pass'
su -s /bin/sh nobody -c '
    ulimit -v 8192 || exit 34
    dd if=/dev/zero of=/dev/null bs=4096 count=1 2>/dev/null || exit 35
    if dd if=/dev/zero of=/dev/null bs=33554432 count=1 2>/dev/null; then exit 36; fi
    exit 0
'
echo 'ISOLATION: address-space cap pass'
rc=0
timeout -s KILL 2 su -s /bin/sh nobody -c 'exec /bin/busybox sleep 20' || rc=$?
test "$rc" = 137 || test "$rc" = 124
echo 'ISOLATION: timeout enforced'
echo 'ISOLATION: trusted probe complete'
poweroff -f
"""


def newc(entries):
    archive = bytearray()
    for ino, (name, mode, content) in enumerate((*entries, ('TRAILER!!!', 0, b'')), 1):
        name = name.encode() + b'\0'
        fields = (ino, mode, 0, 0, 1, 0, len(content), 0, 0, 0, 0, len(name), 0)
        archive.extend(b'070701' + ''.join(f'{value:08x}' for value in fields).encode() + name)
        archive.extend(b'\0' * (-len(archive) % 4))
        archive.extend(content)
        archive.extend(b'\0' * (-len(archive) % 4))
    return bytes(archive)


def contents(disk, path):
    out = BytesIO()
    disk.get_file_from_iso_fp(out, rr_path=path)
    return out.getvalue()


def replace(disk, name, iso_path, data):
    disk.rm_file(iso_path=iso_path, joliet_path=name)
    disk.add_fp(BytesIO(data), len(data), iso_path=iso_path,
                rr_name=name.rsplit('/', 1)[1], joliet_path=name)


def require_digest(path, expected):
    with path.open('rb') as stream:
        digest = sha256()
        while data := stream.read(1024 * 1024):
            digest.update(data)
    if digest.hexdigest() != expected:
        raise ValueError(f'verified input checksum mismatch: {path.name}')


def build_iso(image, output, overlay):
    if output.exists():
        raise FileExistsError(output)
    original = PyCdlib()
    original.open(str(image))
    initrd = contents(original, '/boot/initramfs-virt') + overlay
    replace(original, '/boot/initramfs-virt', '/BOOT/INITRAMFS_VIRT.;1', initrd)
    replace(original, '/boot/syslinux/syslinux.cfg', '/BOOT/SYSLINUX/SYSLINUX.CFG;1', BOOT_CONFIG)
    original.write(str(output))
    original.close()


def package_runtime(path):
    entries = []
    with tarfile.open(path, 'r:gz') as archive:
        for record in archive:
            name = record.name
            required = (name == 'python/bin/python3.12'
                        or name.startswith('python/lib/libpython3.12.so')
                        or name.startswith('python/lib/python3.12/'))
            if not required or re.search(r'/(?:test|tests|ensurepip|tkinter|idlelib|site-packages)/', name):
                continue
            if not re.fullmatch(r'python/[A-Za-z0-9_.+/\-]+', name) or '..' in name.split('/'):
                raise ValueError('invalid Python runtime entry')
            if record.issym():
                if not re.fullmatch(r'[A-Za-z0-9_.+\-]+', record.linkname):
                    raise ValueError('unexpected Python symlink')
                entries.append((name, stat.S_IFLNK | 0o777, record.linkname.encode()))
            elif record.isfile():
                with archive.extractfile(record) as stream:
                    entries.append((name, stat.S_IFREG | (0o555 if record.mode & 0o111 else 0o444), stream.read()))
            elif record.isdir():
                entries.append((name, stat.S_IFDIR | 0o755, b''))
    if not any(name == 'python/bin/python3.12' for name, _, _ in entries):
        raise ValueError('verified runtime executable missing')
    parents = {'python', 'python/bin', 'python/lib'}
    for name, _, _ in entries:
        segments = name.split('/')
        parents.update('/'.join(segments[:i]) for i in range(1, len(segments)))
    present = {name for name, _, _ in entries}
    prefix = [(name, stat.S_IFDIR | 0o755, b'') for name in sorted(parents - present)]
    return gzip.compress(newc(sorted(prefix + entries)), mtime=0)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('alpine_iso', type=Path)
    parser.add_argument('checksum', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    require_digest(args.alpine_iso, args.checksum.read_text(encoding='ascii').split()[0])
    files = (('init', stat.S_IFREG | 0o755, INIT),
             ('isolation-input', stat.S_IFDIR | 0o755, b''),
             ('isolation-input/fixture.txt', stat.S_IFREG | 0o444, b'synthetic input\n'))
    overlay = gzip.compress(newc(files), mtime=0)
    build_iso(args.alpine_iso, args.output, overlay)
    probe = PyCdlib()
    probe.open(str(args.output))
    assert contents(probe, '/boot/initramfs-virt').endswith(overlay)
    assert contents(probe, '/boot/syslinux/syslinux.cfg') == BOOT_CONFIG
    assert probe.eltorito_boot_catalog is not None
    probe.close()
    print(sha256(args.output.read_bytes()).hexdigest(), args.output.name)


if __name__ == '__main__':
    main()
