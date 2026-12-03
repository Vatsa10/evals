from http.client import HTTPConnection
import json
from pathlib import Path
import tempfile
from threading import Thread
import unittest

from evals.server import make_server
from evals.storage import Store


class ServerEdgeTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.store = Store(Path(self.directory.name) / "history.db")
        server = make_server(port=0, store=self.store)
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        self.port = server.server_port

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        return response.status, json.loads(response.read())

    def post(self, body, headers=None):
        return self.request("POST", "/api/traces", body, headers)

    def test_only_loopback_hosts_are_allowed(self):
        for host in ("0.0.0.0", "::", "192.168.1.1", ""):
            with self.subTest(host=host):
                with self.assertRaisesRegex(ValueError, "binds to 127.0.0.1 or localhost"):
                    make_server(host, 0, store=self.store)

    def test_unknown_get_routes_are_not_found(self):
        for path in ("/", "/api", "/api/calibrations", "/api/runs/a/b", "/other/runs", "/health/x"):
            with self.subTest(path=path):
                self.assertEqual(self.request("GET", path), (404, {"error": "Not found"}))

    def test_missing_record_is_not_found(self):
        self.assertEqual(self.request("GET", "/api/traces/missing"), (404, {"error": "Not found"}))

    def test_bad_list_limit_is_bad_request(self):
        for query in ("limit=0", "limit=1001", "limit=abc", "limit=1.5"):
            with self.subTest(query=query):
                status, body = self.request("GET", "/api/runs?" + query)
                self.assertEqual(status, 400)
                self.assertIn("error", body)

    def test_list_filters_by_thread_and_honors_limit(self):
        for thread in ("a", "a", "b"):
            self.post(json.dumps({"name": "t", "thread_id": thread, "input": "q", "observation": {"output": "x"}}))
        status, body = self.request("GET", "/api/traces?thread_id=a&limit=1")
        self.assertEqual(status, 200)
        self.assertEqual([item["thread_id"] for item in body["items"]], ["a"])
        self.assertEqual(len(self.request("GET", "/api/traces?thread_id=a")[1]["items"]), 2)

    def test_get_created_trace_by_id(self):
        status, receipt = self.post(json.dumps({"name": "t", "input": "q", "observation": {"output": "x"}}))
        self.assertEqual((status, receipt["run_id"]), (201, None))
        status, record = self.request("GET", f"/api/traces/{receipt['trace_id']}")
        self.assertEqual((status, record["name"]), (200, "t"))

    def test_post_to_unknown_route_is_not_found(self):
        for path in ("/api/runs", "/api/traces/x", "/health"):
            with self.subTest(path=path):
                self.assertEqual(self.request("POST", path, b"{}")[0], 404)

    def test_empty_or_oversized_body_is_rejected_before_reading(self):
        self.assertEqual(self.post(b"")[0], 413)
        status, body = self.post(b"{}", {"Content-Length": "2000001"})
        self.assertEqual((status, body["error"]), (413, "Trace body must be 1..2000000 bytes"))

    def test_non_numeric_content_length_is_bad_request(self):
        self.assertEqual(self.post(b"{}", {"Content-Length": "abc"})[0], 400)

    def test_invalid_trace_bodies_are_bad_request_and_not_stored(self):
        bodies = (b"not json", b"[]", b'{"name": "t", "observation": {"output": NaN}}',
                  b'{"observation": {}}', b'{"name": "t", "thread_id": 1, "observation": {}}',
                  b'{"name": "t"}')
        for body in bodies:
            with self.subTest(body=body):
                self.assertEqual(self.post(body)[0], 400)
        self.assertEqual(self.store.counts()["traces"], 0)

    def test_duplicate_trace_id_is_bad_request(self):
        body = json.dumps({"id": "fixed", "name": "t", "input": "q", "observation": {"output": "x"}})
        self.assertEqual(self.post(body)[0], 201)
        status, response = self.post(body)
        self.assertEqual((status, response["error"]), (400, "Duplicate traces record: fixed"))

    def test_responses_are_json_and_not_cached(self):
        connection = HTTPConnection("127.0.0.1", self.port, timeout=5)
        self.addCleanup(connection.close)
        connection.request("GET", "/health")
        response = connection.getresponse()
        response.read()
        self.assertEqual(response.getheader("Content-Type"), "application/json; charset=utf-8")
        self.assertEqual(response.getheader("Cache-Control"), "no-store")


if __name__ == "__main__":
    unittest.main()
