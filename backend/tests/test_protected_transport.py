"""Service credentials are scoped to private transports and never redirected."""
import os
import unittest
from unittest.mock import patch
os.environ.setdefault('DATABASE_URL', 'sqlite://')
os.environ.setdefault('JWT_SECRET', 'isolated-transport-test')
from fastapi import HTTPException
from app.services import protected_worker


class TransportTests(unittest.TestCase):
    def test_unix_socket_uses_private_handler_and_bounded_metadata(self):
        class Response:
            def __enter__(self): return self
            def __exit__(self, *_): pass
            def read(self, limit):
                self.limit = limit
                return b'{"cores":[]}'
        response = Response()
        class Opener:
            def open(self, request, timeout):
                self.request = request
                return response
        opener = Opener()
        with patch.dict(os.environ, {'PROTECTED_WORKER_URL': 'unix:///run/osg-protected/control.sock', 'PROTECTED_WORKER_TOKEN': 'x'*64}), patch.object(protected_worker.urllib.request, 'build_opener', return_value=opener) as factory:
            self.assertEqual(protected_worker.call('GET', '/cores'), {'cores': []})
        self.assertTrue(any(isinstance(handler, protected_worker.UnixHandler) for handler in factory.call_args.args))
        self.assertEqual(opener.request.full_url, 'http://osg-worker/cores')
        self.assertEqual(response.limit, 262145)

    def test_remote_plaintext_control_service_is_rejected(self):
        with patch.dict(os.environ, {'PROTECTED_WORKER_URL': 'http://example.com:8091', 'PROTECTED_WORKER_TOKEN': 'x'*64}):
            with self.assertRaises(HTTPException) as error:
                protected_worker.call('GET', '/cores')
        self.assertEqual(error.exception.status_code, 503)


if __name__ == '__main__': unittest.main()
