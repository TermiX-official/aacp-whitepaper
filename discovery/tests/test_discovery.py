import json
import sys
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from check_discovery import PUBLIC, PATHS, MAX_BYTES, probe, validate_body, validate_manifest


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.manifest = (PUBLIC / '.well-known/agent.json').read_bytes()
        self.llms = (PUBLIC / 'llms.txt').read_bytes()

    def test_local_files(self):
        validate_body(PATHS[0], 'text/plain; charset=utf-8', self.llms)
        validate_body(PATHS[1], 'application/json', self.manifest)

    def test_invented_price_rejected(self):
        data = json.loads(self.manifest)
        data['pricing']['fixed_platform_price'] = '0.05'
        with self.assertRaises(ValueError):
            validate_manifest(json.dumps(data))

    def test_wrong_chain_rejected(self):
        data = json.loads(self.manifest)
        data['api']['chains'][0]['chain_id'] = 1
        with self.assertRaises(ValueError):
            validate_manifest(json.dumps(data))

    def test_missing_registration_rejected(self):
        data = json.loads(self.manifest)
        del data['registration']
        with self.assertRaises(KeyError):
            validate_manifest(json.dumps(data))

    def test_model_list_rejected(self):
        with self.assertRaises(ValueError):
            validate_body(PATHS[0], 'text/plain', b'OpenAI: gpt-4')

    def test_html_fallback_rejected(self):
        with self.assertRaises(ValueError):
            validate_body(PATHS[1], 'text/html', b'<html>Home</html>')

    def test_invalid_json_rejected(self):
        with self.assertRaises(ValueError):
            validate_body(PATHS[1], 'application/json', b'{')

    def test_oversized_body_rejected(self):
        with self.assertRaises(ValueError):
            validate_body(PATHS[0], 'text/plain', b'x' * (MAX_BYTES + 1))

    def test_http_probes(self):
        manifest, llms = self.manifest, self.llms
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def do_GET(self):
                routes = {PATHS[0]: (200, 'text/plain', llms), PATHS[1]: (200, 'application/json', manifest),
                          '/missing': (404, 'text/plain', b'not found'), '/redirect': (302, 'text/plain', b'')}
                status, mime, body = routes.get(self.path, (404, 'text/plain', b''))
                self.send_response(status)
                self.send_header('Content-Type', mime)
                if status == 302:
                    self.send_header('Location', PATHS[0])
                self.end_headers()
                self.wfile.write(body)
        with ThreadingHTTPServer(('127.0.0.1', 0), Handler) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            try:
                base = f'http://127.0.0.1:{server.server_port}'
                for path in PATHS:
                    with self.subTest(path=path):
                        result = probe(base, path)
                        self.assertTrue(result['passed'], result)
                        self.assertEqual(len(result['sha256']), 64)
                self.assertEqual(probe(base, '/missing')['status'], 404)
                result = probe(base, '/redirect')
                self.assertEqual(result['status'], 302)
                self.assertFalse(result['passed'])
            finally:
                server.shutdown()
                worker.join()


if __name__ == '__main__':
    unittest.main()
