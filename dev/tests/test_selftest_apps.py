"""6.1: `mlsk selftest` has rows for the applications of the user."""
import sys
import tempfile
import unittest
from pathlib import Path

sys.path[:0] = [str(Path(__file__).resolve().parents[2] / 'src'), str(Path(__file__).parent)]
import app_health
import app_intent
import selftest
from _sample_config import sample_config

IP = '192.0.2.20'


def entry(slug, deployment='deployed', web=True):
    value = {'slug': slug, 'name': slug.title(), 'deployment': deployment, 'integrations': {'dns': web, 'kuma': web}}
    if web:
        value.update({'hostname': slug + '.example.org', 'url': 'https://' + slug + '.example.org'})
    return value


class Docker:
    """Answers `docker ps` and `docker inspect` for the compose projects of the user applications."""

    def __init__(self, states=None, ps_code=0):
        self.states, self.ps_code, self.calls = states or {}, ps_code, []

    def __call__(self, args, timeout=20):
        self.calls.append(args)
        if args[:2] == ['docker', 'ps']:
            label = next((a for a in args if a.startswith('label=com.docker.compose.project=')), '')
            if 'managed' in ' '.join(args):
                return 0, 'blog\nvaultwarden\n'
            slug = label.rsplit('=', 1)[-1].removeprefix('mlsk-')
            return self.ps_code, ('id-' + slug + '\n') if slug in self.states else ''
        if args[:2] == ['docker', 'inspect']:
            slug = args[-1].removeprefix('id-')
            return 0, self.states[slug]
        return 0, ''


class Rows(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        (self.root / '_lab').mkdir()

    def context(self, apps, docker=None, dns=None, http=None):
        return selftest.Context(sample_config(ip=IP), self.root, apps=apps, run=docker or Docker(),
                                dns=dns or (lambda server, name: [IP]), http=http or (lambda url, timeout=10: (200, '')))

    def rows(self, apps, **kwargs):
        outcome = selftest.user_apps_check(self.context(apps, **kwargs))
        return {(r.name): r for r in (outcome if isinstance(outcome, list) else [outcome])}

    def test_no_application_is_one_skipped_row(self):
        rows = self.rows([])
        self.assertEqual(list(rows), ['your applications'])
        self.assertEqual(rows['your applications'].status, selftest.SKIPPED)

    def test_a_saved_or_prepared_application_is_skipped_and_docker_is_not_asked(self):
        docker = Docker()
        rows = self.rows([entry('draft', 'saved'), entry('prep', 'prepared')], docker=docker)
        self.assertEqual({r.status for r in rows.values()}, {selftest.SKIPPED})
        self.assertEqual(docker.calls, [])

    def test_an_application_that_was_stopped_on_purpose_is_skipped(self):
        rows = self.rows([entry('blog')], docker=Docker({}))
        self.assertEqual(rows['Blog'].status, selftest.SKIPPED)
        self.assertIn('mlsk start blog', rows['Blog'].detail)

    def test_a_healthy_application_passes_all_three_rows(self):
        app_intent.set_running(self.root, 'blog', True)
        rows = self.rows([entry('blog')], docker=Docker({'blog': 'running|0|healthy'}))
        self.assertEqual({name: r.status for name, r in rows.items()},
                         {'Blog containers': selftest.PASS, 'Blog DNS': selftest.PASS, 'Blog HTTPS': selftest.PASS})

    def test_an_application_without_a_web_address_has_only_the_containers_row(self):
        app_intent.set_running(self.root, 'jobs', True)
        rows = self.rows([entry('jobs', web=False)], docker=Docker({'jobs': 'running|0|'}))
        self.assertEqual(list(rows), ['Jobs containers'])

    def test_every_kind_of_trouble_is_a_failed_row_with_a_next_step(self):
        app_intent.set_running(self.root, 'blog', True)
        cases = [('Blog containers', Docker({'blog': 'restarting|1|'}), {}), ('Blog containers', Docker({'blog': 'running|0|unhealthy'}), {}),
                 ('Blog containers', Docker({'blog': 'exited|3|'}), {}), ('Blog containers', Docker({}), {}),
                 ('Blog containers', Docker({'blog': 'running|0|'}, ps_code=1), {}),
                 ('Blog DNS', Docker({'blog': 'running|0|'}), {'dns': lambda server, name: ['10.0.0.9']}),
                 ('Blog DNS', Docker({'blog': 'running|0|'}), {'dns': lambda server, name: []}),
                 ('Blog HTTPS', Docker({'blog': 'running|0|'}), {'http': lambda url, timeout=10: (502, '')})]
        for name, docker, kwargs in cases:
            with self.subTest(name=name, docker=docker.states, kwargs=list(kwargs)):
                rows = self.rows([entry('blog')], docker=docker, **kwargs)
                self.assertEqual(rows[name].status, selftest.FAIL, rows[name].detail)

    def test_a_dns_or_http_error_is_a_failed_row_not_a_crash(self):
        app_intent.set_running(self.root, 'blog', True)

        def broken(*args, **kwargs):
            raise OSError('down')

        rows = self.rows([entry('blog')], docker=Docker({'blog': 'running|0|'}), dns=broken, http=broken)
        self.assertEqual((rows['Blog DNS'].status, rows['Blog HTTPS'].status), (selftest.FAIL, selftest.FAIL))

    def test_an_application_that_answers_401_or_404_is_alive(self):
        app_intent.set_running(self.root, 'blog', True)
        for code in (401, 403, 404):
            rows = self.rows([entry('blog')], docker=Docker({'blog': 'running|0|'}), http=lambda url, timeout=10, code=code: (code, ''))
            self.assertEqual(rows['Blog HTTPS'].status, selftest.PASS)

    def test_the_core_row_does_not_call_a_user_container_a_stranger(self):
        context = self.context([{'slug': 'vaultwarden', 'name': 'Vaultwarden'}, entry('blog')], docker=Docker())
        self.assertEqual(selftest.core_services_check(context).status, selftest.PASS)

    def test_the_rows_are_registered_as_a_check_of_the_run(self):
        self.assertIn(('Applications', selftest.user_apps_check), selftest.CHECKS)


class Health(unittest.TestCase):
    def test_a_helper_names_what_is_wrong(self):
        run = Docker({'blog': 'restarting|1|\nrunning|0|unhealthy\nrunning|0|healthy'})
        self.assertEqual(app_health.problems(run, 'blog'), (None, ['restarting', 'unhealthy']))
        self.assertEqual(app_health.problems(Docker({'blog': 'running|0|healthy'}), 'blog'), (None, []))
        self.assertEqual(app_health.problems(Docker({}), 'blog'), (None, ['containers are missing']))


if __name__ == '__main__':
    unittest.main()
