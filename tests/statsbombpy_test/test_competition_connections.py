"""Exercise connection ownership and cache reuse in competition workers."""

from functools import partial
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import multiprocessing
import warnings

import pytest
from requests_cache import CachedSession

from statsbombpy import api_client, cache, public, sb
from statsbombpy.config import OPEN_DATA_PATHS


class _FixtureHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/competitions.json":
            data = [{
                "country_name": "Test",
                "competition_name": "League",
                "season_name": "2026",
                "competition_gender": "male",
                "competition_id": 1,
                "season_id": 1,
            }]
        elif self.path == "/matches/1/1.json":
            data = [{"match_id": 1}, {"match_id": 2}]
        elif self.path.startswith(("/events/", "/frames/")):
            match_id = int(self.path.rsplit("/", 1)[1].split(".", 1)[0])
            event_id = f"event-{match_id}-connection-{self.client_address[1]}"
            if self.path.startswith("/events/"):
                data = [{
                    "id": event_id,
                    "type": {"id": 30, "name": "Pass"},
                    "period": 1,
                }]
            else:
                data = [{
                    "event_uuid": event_id,
                    "visible_area": [],
                    "freeze_frame": [{
                        "teammate": True,
                        "actor": True,
                        "keeper": False,
                        "location": [1.0, 2.0],
                    }],
                }]
        else:
            self.send_error(404)
            return
        body = json.dumps(data).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def _serve(ready):
    with ThreadingHTTPServer(("127.0.0.1", 0), _FixtureHandler) as server:
        server.daemon_threads = True
        ready.put(server.server_port)
        server.serve_forever()


@pytest.fixture
def fixture_server():
    # Keep the server in a separate process so the test does not fork a parent
    # with server threads or server sockets of its own.
    context = multiprocessing.get_context("spawn")
    ready = context.Queue()
    server = context.Process(target=_serve, args=(ready,))
    server.start()
    try:
        yield f"http://127.0.0.1:{ready.get(timeout=10)}"
    finally:
        server.terminate()
        server.join(timeout=5)
        if server.is_alive():
            server.kill()
            server.join(timeout=5)
        ready.close()
        ready.join_thread()


@pytest.mark.skipif(
    "fork" not in multiprocessing.get_all_start_methods(),
    reason="Requires inherited connections from fork",
)
@pytest.mark.parametrize("endpoint", ["events", "frames"])
def test_competition_workers_use_separate_connections(
    endpoint, fixture_server, monkeypatch, tmp_path
):
    with CachedSession(str(tmp_path / "responses"), expire_after=600) as session:
        session.trust_env = False
        monkeypatch.setattr(session, "get", partial(session.get, timeout=5))
        for module in (cache, public, api_client):
            monkeypatch.setattr(module, "session", session)
        monkeypatch.setattr(sb, "Pool", multiprocessing.get_context("fork").Pool)
        # One worker makes inherited socket reuse deterministic, without
        # concurrent readers competing for the same HTTP response.
        monkeypatch.setattr(sb, "MAX_CONCURRENCY", 1)
        for key, path in {
            "competitions": "/competitions.json",
            "matches": "/matches/{competition_id}/{season_id}.json",
            "events": "/events/{match_id}.json",
            "frames": "/frames/{match_id}.json",
        }.items():
            monkeypatch.setitem(OPEN_DATA_PATHS, key, fixture_server + path)

        # Seed one match in the cache and leave its HTTP connection open in
        # the parent. Workers should read this entry but open their own
        # connection for the second, uncached match.
        response_key = "id" if endpoint == "events" else "event_uuid"
        cached_url = f"{fixture_server}/{endpoint}/1.json"
        seeded = session.get(cached_url)
        seeded.raise_for_status()
        parent_id = seeded.json()[0][response_key]
        parent_connection = parent_id.rsplit("-", 1)[1]

        with warnings.catch_warnings():
            warnings.simplefilter("ignore", api_client.NoAuthWarning)
            result = getattr(sb, f"competition_{endpoint}")(
                "Test", "League", "2026", creds={}
            )

        ids = dict(zip(result["match_id"], result[response_key]))
        assert set(ids) == {1, 2}
        assert ids[1] == parent_id
        assert ids[2].rsplit("-", 1)[1] != parent_connection

        # Worker responses remain available in the same SQLite cache.
        for match_id in (1, 2):
            response = session.get(f"{fixture_server}/{endpoint}/{match_id}.json")
            assert response.from_cache
            assert response.json()[0][response_key] == ids[match_id]

        # Resetting child adapters must leave the parent's connection usable.
        response = session.get(f"{fixture_server}/{endpoint}/3.json")
        response.raise_for_status()
        assert response.json()[0][response_key].rsplit("-", 1)[1] == parent_connection
