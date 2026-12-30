import base64
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest

from statsbombpy import api_client
from statsbombpy.cache import session


@pytest.fixture
def server():
    """Answers every request with the name of the user who sent it, and counts them."""
    requests = []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            login = self.headers["Authorization"].split()[1]
            user = base64.b64decode(login).decode().split(":")[0]
            requests.append(user)
            body = json.dumps([user]).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args):
            pass

    http = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    session.cache.clear()
    yield f"http://127.0.0.1:{http.server_port}/competitions", requests
    session.cache.clear()
    http.shutdown()
    http.server_close()


def test_each_login_gets_its_own_answer(server):
    url, requests = server
    alice = {"user": "alice", "passwd": "secret"}
    bob = {"user": "bob", "passwd": "secret"}

    assert api_client.get_resource(url, alice) == ["alice"]
    assert api_client.get_resource(url, bob) == ["bob"]
    # The same login is still served from the cache.
    assert api_client.get_resource(url, alice) == ["alice"]
    assert requests == ["alice", "bob"]
    # The login itself is not readable in the cache keys.
    assert not any("alice" in key for key in session.cache.responses)
