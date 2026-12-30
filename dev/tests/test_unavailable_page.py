"""A service that stands still: its address says so instead of `502 Bad Gateway`, checked with the real nginx where there is one."""
import http.client
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'src'))
import default_site
from cli import proxy


def free():
    with socket.socket() as found:
        found.bind(('127.0.0.1', 0))
        return found.getsockname()[1]


class Unavailable(unittest.TestCase):
    def test_the_words(self):
        text = default_site.unavailable_config()
        self.assertIn('It may be starting or being backed up. Try again in a few minutes.', text)
        self.assertNotIn('404', text)
        with self.assertRaises(ValueError):
            default_site.unavailable_config('$host')

    @unittest.skipUnless(shutil.which('nginx'), 'no nginx here')
    def test_with_nginx(self):
        with tempfile.TemporaryDirectory() as folder:
            port, own = free(), free()
            # As in Nginx Proxy Manager: the location has a header of its own, and a name that is resolved only when somebody comes.
            Path(folder, 'nginx.conf').write_text(f"""daemon off; pid {folder}/pid; error_log {folder}/error.log;
events {{}}
http {{ access_log off; client_body_temp_path {folder}/a; proxy_temp_path {folder}/b; fastcgi_temp_path {folder}/c; uwsgi_temp_path {folder}/d; scgi_temp_path {folder}/e;
  server {{ listen 127.0.0.1:{own}; location / {{ return 502 'of the service'; }} }}
  server {{ listen 127.0.0.1:{port}; server_name localhost;
    {default_site.unavailable_config()}{proxy.TO_HTTPS}
    location /runs {{ proxy_pass http://127.0.0.1:{own}; }}
    location / {{ add_header X-Served-By $host; proxy_pass http://127.0.0.1:1; }} }} }}
""")
            running = subprocess.Popen(['nginx', '-p', folder, '-c', folder + '/nginx.conf'], stderr=subprocess.PIPE, text=True)
            try:
                for _ in range(50):
                    try:
                        socket.create_connection(('127.0.0.1', port), 1).close()
                        break
                    except OSError:
                        self.assertIsNone(running.poll(), running.poll() is not None and running.stderr.read())
                        time.sleep(0.1)

                def ask(path):
                    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                    connection.request('GET', path)
                    answer = connection.getresponse()
                    said = answer.status, answer.getheader('Retry-After'), answer.getheader('Content-Type'), answer.read().decode()
                    connection.close()
                    return said
                status, retry, kind, body = ask('/settings')
                self.assertEqual((status, retry, kind), (503, '120', 'text/html'))
                self.assertIn('<span>not available</span>', body)
                self.assertEqual(ask('/runs')[::3], (502, 'of the service'), 'what the service itself says stays')
            finally:
                running.terminate()
                running.communicate(timeout=10)


if __name__ == '__main__':
    unittest.main()
