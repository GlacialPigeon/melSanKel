"""Fake Telegram and ntfy servers on a local port: the real HTTP code runs, only the internet is missing.

`FakeTelegram` answers the Bot API calls the bot and the notifier make. `FakeNtfy` takes the posts of
`notifications.send_ntfy`. Both keep what they received so a test can look at it."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = '123456:TESTtokenTESTtokenTESTtokenTEST12'


class _Server:
    def __init__(self):
        self.lock = threading.Lock()
        self.received = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                size = int(self.headers.get('Content-Length') or 0)
                body = self.rfile.read(size)
                status, answer = outer.answer(self.path, body, {k.lower(): v for k, v in self.headers.items()})
                payload = answer if isinstance(answer, bytes) else json.dumps(answer).encode()
                self.send_response(status)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            do_GET = do_POST

        self.httpd = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    @property
    def address(self):
        return '127.0.0.1:%d' % self.httpd.server_address[1]

    def start(self):
        self.thread.start()
        return self

    def stop(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()


class FakeTelegram(_Server):
    """`updates` is what getUpdates hands out once; `sent` are the sendMessage payloads, in order."""

    def __init__(self, token=TOKEN):
        super().__init__()
        self.token, self.updates, self.sent, self.edited, self.answered, self.menu, self.calls = token, [], [], [], [], None, []
        self.fail_next = 0       # this many calls answer HTTP 500
        self.acknowledged = 0    # updates below the last `offset` are forgotten, as by the real server

    @property
    def base_url(self):
        return 'http://' + self.address

    def push(self, update):
        """Queue an update with the next update_id, as Telegram numbers them."""
        with self.lock:
            self.updates.append(dict(update, update_id=len(self.updates) + self.acknowledged + 1))

    def answer(self, path, body, headers):
        with self.lock:
            if not path.startswith('/bot' + self.token + '/'):
                return 404, {'ok': False}
            method = path.rsplit('/', 1)[1]
            data = json.loads(body or b'{}')
            self.calls.append(method)
            if self.fail_next:
                self.fail_next -= 1
                return 500, {'ok': False}
            if method == 'getUpdates':
                offset = data.get('offset')
                if offset is not None:
                    kept = [u for u in self.updates if u['update_id'] >= offset]
                    self.acknowledged += len(self.updates) - len(kept)
                    self.updates = kept
                return 200, {'ok': True, 'result': list(self.updates)}
            if method == 'sendMessage':
                self.sent.append(data)
                return 200, {'ok': True, 'result': {'message_id': len(self.sent)}}
            if method == 'editMessageText':
                self.edited.append(data)
            elif method == 'answerCallbackQuery':
                self.answered.append(data)
            elif method == 'setMyCommands':
                self.menu = data['commands']
            return 200, {'ok': True, 'result': True}

    def texts(self):
        with self.lock:
            return [item['text'] for item in self.sent]


class FakeNtfy(_Server):
    """`posts` are (topic, headers, text) of every publish; a wrong token is refused like the real server does."""

    def __init__(self, token='tk_test123'):
        super().__init__()
        self.token, self.posts = token, []

    def answer(self, path, body, headers):
        with self.lock:
            if headers.get('authorization') != 'Bearer ' + self.token:
                return 401, {'error': 'unauthorized'}
            self.posts.append((path.lstrip('/'), headers, body.decode()))
            return 200, {'id': 'x', 'event': 'message'}
