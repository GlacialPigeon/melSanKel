#!/usr/bin/env python3
"""Disks are prepared by the owner: what is ready, what is missing, and the one list to choose a place from."""
import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'src'))
import answers
import host_storage

GIB = 1024**3


def disk(path, size, children=(), **more):
    return {'type': 'disk', 'path': path, 'size': size * GIB, 'children': list(children), **more}


def part(path, size, fstype=None, mounted=(), **more):
    return {'type': 'part', 'path': path, 'size': int(size * GIB), 'fstype': fstype, 'mountpoints': list(mounted) or [None], 'uuid': path[-1] * 8, **more}


SYSTEM = disk('/dev/sda', 80, [part('/dev/sda1', 1, 'vfat', ['/boot/efi']), part('/dev/sda2', 78.9, 'ext4', ['/'])], rota=True, model='Virtual Disk')


class Disks(unittest.TestCase):
    def setUp(self):
        answers.reset()
        self.devices, self.options, self.lasting = [SYSTEM], {}, True
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        for item in (patch.object(host_storage, 'block_devices', lambda: self.devices), patch.object(host_storage, 'mount_info', self.mount),
                     patch.object(host_storage, 'persistent_mount', lambda info: self.lasting), patch.object(host_storage, 'command', return_value=''),
                     patch.object(host_storage.shutil, 'which', return_value=None), patch.object(host_storage, '_chosen', None),
                     patch.object(host_storage.shutil, 'disk_usage', lambda path: SimpleNamespace(total=29.4 * GIB, free=(66.1 if path == '/' else 27.8) * GIB))):
            item.start()
            self.addCleanup(item.stop)

    def mount(self, path):
        for item in host_storage.flat_devices(self.devices):
            if path in (item.get('mountpoints') or []):
                return {'source': item['path'], 'target': path, 'fstype': item['fstype'], 'uuid': item['uuid'], 'options': self.options.get(path, 'rw,relatime')}
        return {}

    def missing(self, *devices, kinds=('ext4',)):
        self.devices = [SYSTEM, *devices]
        ready, waiting = host_storage.disks(kinds)
        return [item['path'] for item in ready], {item['source']: item['missing'] for item in waiting}

    def test_what_is_missing(self):
        whole = lambda **more: disk('/dev/sdb', 30, uuid='b' * 8, **more)
        self.assertEqual(self.missing(), ([], {}))
        self.assertEqual(self.missing(whole()), ([], {'/dev/sdb': 'not formatted'}))
        self.assertEqual(self.missing(whole(fstype='exfat', mountpoints=['/mnt/usb'])), ([], {'/dev/sdb': 'exfat, ext4 is needed'}))
        self.assertEqual(self.missing(whole(fstype='ext4')), ([], {'/dev/sdb': 'not mounted'}))
        self.assertEqual(self.missing(whole(fstype='ext4', mountpoints=['/srv/x']))[1], {'/dev/sdb': 'mounted in /srv/x, a folder under /mnt or /media is needed'})
        self.assertEqual(self.missing(whole(fstype='ext4', mountpoints=['/mnt/my disk']))[1], {'/dev/sdb': 'mounted in /mnt/my disk, a name without spaces and special characters is needed'})
        good = whole(fstype='ext4', mountpoints=['/mnt/data'])
        self.assertEqual(self.missing(good), (['/mnt/data'], {}))
        self.options['/mnt/data'] = 'ro,relatime'
        self.assertEqual(self.missing(good)[1], {'/dev/sdb': 'mounted in /mnt/data, but read-only'})
        self.options, self.lasting = {}, False
        self.assertEqual(self.missing(good)[1], {'/dev/sdb': 'mounted in /mnt/data, but not in /etc/fstab'})

    def test_partitions_and_file_systems(self):
        two = disk('/dev/sdc', 500, [part('/dev/sdc1', 0.5, 'vfat'), part('/dev/sdc2', 100, 'ntfs'), part('/dev/sdc3', 399, 'xfs', ['/mnt/big'])])
        self.assertEqual(self.missing(two), ([], {'/dev/sdc2': 'ntfs, ext4 is needed', '/dev/sdc3': 'xfs, ext4 is needed'}), 'small partitions of Windows are not worth a line')
        self.assertEqual(self.missing(two, kinds=('ext4', 'xfs'))[0], ['/mnt/big'])

    def test_what_is_never_offered(self):
        beside = {**SYSTEM, 'children': [*SYSTEM['children'], part('/dev/sda3', 100, 'ext4', ['/mnt/rest']), part('/dev/sda4', 9, 'ntfs')]}
        self.devices = [beside, disk('/dev/zram0', 2), disk('/dev/loop0', 2), disk('/dev/sdd', 0), disk('/dev/sde', 8, fstype='swap', mountpoints=['[SWAP]'])]
        ready, waiting = host_storage.disks()
        self.assertEqual([item['path'] for item in ready], ['/mnt/rest'], 'a partition beside the system is a place when it is ready')
        self.assertEqual(waiting, [], 'the other partitions of the system are not shown')
        volume = {'type': 'lvm', 'path': '/dev/mapper/vg-root', 'size': 70 * GIB, 'fstype': 'ext4', 'mountpoints': ['/']}
        self.devices = [disk('/dev/sda', 80, [{**part('/dev/sda3', 78, 'LVM2_member'), 'children': [volume]}])]
        self.assertEqual(host_storage.disks(), ([], []))

    def choose(self, *typed):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch('builtins.input', side_effect=typed) as asked, patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
            result = host_storage.choose()
        return result, out.getvalue(), asked.call_count

    def test_without_another_disk_nothing_is_asked(self):
        result, text, asked = self.choose()
        self.assertEqual((result, asked), (('/opt/stacks', {}), 0))
        self.assertIn('  System disk    HDD · 80.0 GiB, 66.1 GiB free\n  Data folder    /opt/stacks\n  Docker data    /var/lib/docker\n', text)
        self.assertEqual(host_storage.data_disk(), '')
        again = io.StringIO()
        with contextlib.redirect_stdout(again), patch.dict('os.environ', {'LC_ALL': 'C.UTF-8', 'COLUMNS': '80'}):
            host_storage.show_saved('/opt/stacks', {})
        self.assertEqual(again.getvalue(), text)

    def test_the_list(self):
        self.devices = [SYSTEM, disk('/dev/sdb', 30, fstype='ext4', mountpoints=['/mnt/data'], uuid='bbbb', rota=True), disk('/dev/sdd', 30), disk('/dev/sdc1', 250, fstype='exfat')]
        result, text, _ = self.choose('2')
        self.assertEqual(result, ('/mnt/data/melSanKel', {'mountpoint': '/mnt/data', 'uuid': 'bbbb', 'fstype': 'ext4'}))
        self.assertIn('''
  Where should your data go?
  This is everything the services keep: files, documents, databases and Docker.

  [1] On the disk of this server, 66.1 GiB free
  [2] /mnt/data   29.4 GiB, 27.8 GiB free
  [3] Check the disks again

  Not ready:
    /dev/sdd     30.0 GiB  not formatted
    /dev/sdc1   250.0 GiB  exfat, ext4 is needed

  A disk is ready when it:
    - is formatted as ext4
    - is mounted in a folder under /mnt or /media
    - is mounted after every restart (/etc/fstab, best with the option nofail)
  melSanKel never formats or mounts a disk.
''', text)
        self.assertTrue(all(len(line) <= 80 for line in text.splitlines()), text)
        self.assertIn('  Data folder    /mnt/data/melSanKel\n  Docker data    /mnt/data/melSanKel/_docker\n', text)
        self.assertIn('smaller than 64 GB', text)
        self.assertEqual(host_storage.data_disk(), '/mnt/data')
        self.assertEqual(self.choose('1')[0], ('/opt/stacks', {}))

    def test_a_disk_is_prepared_in_another_window(self):
        empty, done = disk('/dev/sdb', 30), disk('/dev/sdb', 30, fstype='ext4', mountpoints=['/mnt/data'], uuid='bbbb')
        self.devices = [SYSTEM, empty]
        typed = iter(['2', '2'])

        def answer(_prompt):
            value = next(typed)
            self.devices = [SYSTEM, done]
            return value
        out = io.StringIO()
        with contextlib.redirect_stdout(out), patch('builtins.input', answer):
            self.assertEqual(host_storage.choose()[0], '/mnt/data/melSanKel')
        self.assertEqual(out.getvalue().count('Not ready:'), 1, 'when every disk is ready the rules are not shown')

    def test_the_check_before_every_start(self):
        self.devices = [SYSTEM, disk('/dev/sdb', 30, fstype='ext4', mountpoints=['/mnt/data'], uuid='bbbb')]
        config = {'storage': {'mountpoint': '/mnt/data', 'uuid': 'bbbb', 'fstype': 'ext4'}}
        host_storage.verify(config)
        self.devices = [SYSTEM]
        self.assertRaises(host_storage.StorageUnavailable, host_storage.verify, config)


class Fstab(unittest.TestCase):
    """A disk may stand in fstab under any name that mount knows (found on the Debian VM: LABEL= was not recognised)."""
    WHOLE = {'type': 'disk', 'path': '/dev/sdb', 'fstype': 'ext4', 'uuid': 'aa-11', 'label': 'backup', 'mountpoints': ['/mnt/backup']}
    PART = {'type': 'part', 'path': '/dev/sdc1', 'fstype': 'ext4', 'uuid': 'bb-22', 'label': 'my disk', 'partuuid': 'cc-33', 'partlabel': 'copies', 'mountpoints': ['/mnt/other']}

    def lasting(self, name, item, options='defaults,nofail', extra=()):
        drives = [self.WHOLE, {'type': 'disk', 'path': '/dev/sdc', 'children': [self.PART]}, *extra]
        with tempfile.TemporaryDirectory() as temp, patch.object(host_storage, 'block_devices', return_value=drives):
            table, target = Path(temp) / 'fstab', item['mountpoints'][0]
            table.write_text(f'{name} {target} ext4 {options} 0 2\n')
            return host_storage.persistent_mount({'target': target, 'fstype': 'ext4', 'uuid': item['uuid'], 'source': item['path']}, table)

    def test_names(self):
        for name in ('LABEL=backup', 'LABEL="backup"', 'UUID=aa-11', 'UUID=AA-11', '/dev/sdb'):
            self.assertTrue(self.lasting(name, self.WHOLE), name)
        for name in ('LABEL=my\\040disk', 'PARTUUID=CC-33', 'PARTLABEL=copies', 'UUID=bb-22'):
            self.assertTrue(self.lasting(name, self.PART), name)
        for name in ('LABEL=other', 'LABEL=', 'LABEL=Backup', 'PARTLABEL=copies', 'UUID=bb-22', 'backup'):
            self.assertFalse(self.lasting(name, self.WHOLE), name)
        self.assertFalse(self.lasting('LABEL=backup', self.WHOLE, 'defaults,noauto'))
        self.assertFalse(self.lasting('LABEL=backup', self.WHOLE, extra=[{**self.WHOLE, 'path': '/dev/sdd', 'uuid': 'dd'}]), 'two disks with the same name')


if __name__ == '__main__':
    unittest.main()
