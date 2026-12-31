#!/usr/bin/env python3
"""The images of a backup are downloaded in the same versions; a registry without the old digest gives the current one."""
import io
import sys
import types
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import restore_images as images

EXACT = 'traefik/whoami@sha256:' + 'a' * 64


class Fetch(unittest.TestCase):
    def fetch(self, image, digest, offered, here=(), said=''):
        calls = []

        def run(args):
            calls.append(args[1:2] + args[-1:] if args[1] == 'pull' else args[1:])
            return types.SimpleNamespace(returncode=0 if args[1] == 'tag' or args[-1] in offered else 1, stderr=said)
        out = io.StringIO()
        with patch.object(images, 'present', lambda name, wanted: name in here), redirect_stdout(out), redirect_stderr(out):
            images.fetch(image, digest, 'linux/arm64', run)
        return calls, out.getvalue()

    def test_the_exact_version_gets_the_name_of_the_compose_file(self):
        calls, _ = self.fetch('traefik/whoami:latest', EXACT, {EXACT})
        self.assertEqual(calls, [['pull', EXACT], ['tag', EXACT, 'traefik/whoami:latest']])

    def test_a_pinned_name_is_not_tagged(self):
        pinned = 'traefik/whoami:v1@sha256:' + 'a' * 64
        self.assertEqual(self.fetch(pinned, EXACT, {EXACT})[0], [['pull', EXACT]])

    def test_the_current_version_when_the_old_one_is_gone(self):
        calls, text = self.fetch('traefik/whoami:v1', EXACT, {'traefik/whoami:v1'})
        self.assertEqual(calls, [['pull', EXACT], ['pull', 'traefik/whoami:v1']])
        self.assertIn('no longer offered', ' '.join(text.split()))

    def test_nothing_to_do_and_nothing_found(self):
        self.assertEqual(self.fetch('a:1', '', set(), here=('a:1',))[0], [])
        with self.assertRaisesRegex(RuntimeError, 'cannot be downloaded: a:1'):
            self.fetch('a:1', '', set())
        with self.assertRaisesRegex(RuntimeError, r'cannot be downloaded: a:1\. Docker said: manifest unknown\. Check the internet connection, then try again\.$'):
            self.fetch('a:1', '', set(), said='Error\nmanifest unknown\n')

    def test_the_limit_of_docker_hub_is_named(self):
        for said in ('toomanyrequests: You have reached your unauthenticated pull rate limit.', 'HTTP 429 Too Many Requests'):
            with self.assertRaisesRegex(RuntimeError, r'cannot be downloaded: a:1\. Docker Hub allows no more downloads right now\. Try again in a few hours\.$'):
                self.fetch('a:1', 'a@sha256:' + 'b' * 64, {'a:1'}, said=said)

    def test_only_a_core_service_stops_the_restore(self):
        def fetch(image, *_):
            raise RuntimeError('its image cannot be downloaded: ' + image)
        with patch.object(images, 'needed', lambda folder, slug, recorded: [(slug + ':1', '')]), patch.object(images, 'fetch', fetch), patch.object(images, 'present', return_value=False):
            self.assertEqual(images.fetch_all(Path('/x'), ['blog'], {}, 'linux/arm64', core=['pihole']), {'blog': 'its image cannot be downloaded: blog:1'})
            with self.assertRaisesRegex(RuntimeError, 'pihole'):
                images.fetch_all(Path('/x'), ['pihole', 'blog'], {}, 'linux/arm64', core=['pihole'])

    def test_the_notice_comes_once_and_only_when_something_is_downloaded(self):
        for here, expected in ((('a:1',), ['notice', 'b:1', 'c:1']), (('a:1', 'b:1', 'c:1'), [])):
            seen = []
            with patch.object(images, 'needed', lambda folder, slug, recorded: [(slug + ':1', '')]), \
                    patch.object(images, 'present', lambda image, digest: image in here), patch.object(images, 'fetch', lambda image, *_: seen.append(image)):
                self.assertEqual(images.fetch_all(Path('/x'), ['a', 'b', 'c'], {}, 'linux/arm64', notice=lambda: seen.append('notice')), {})
            self.assertEqual(seen, expected)


if __name__ == '__main__':
    unittest.main()
