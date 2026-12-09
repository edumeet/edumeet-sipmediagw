import os
import sys
from unittest.mock import AsyncMock, Mock, patch

import httpx
import pytest

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..', '..')))
from deploy.proxyAPI import proxy

pytestmark = pytest.mark.usefixtures("disable_proxy_monitor_gateways")

TOKEN = "eyJhbGciOiJSUzI1NiJ9.eyJzdWIiOiI2In0.c2lnbmF0dXJl"
ORIGIN = "https://edumeet.example.org"


class FakeRedis:
    def __init__(self, entries=None):
        self.values = dict(entries or {})

    def get(self, key):
        return self.values.get(key)

    def incr(self, key):
        self.values[key] = int(self.values.get(key) or 0) + 1
        return self.values[key]

    def expire(self, key, seconds):
        return True


# The phone and the sign-in page know a call by its id (c1), the launcher knows the gateway (gw1).
def gateway(state="started", room="test-vcc", name="PCSS 026a", call="c1"):
    entry = {"gw_ip": "gw.example.org:443", "gw_state": state, "room": room, "peer_name": name}
    if state == "started" and call:
        entry.update({"call_id": call, "call_for": ""})
    return proxy.gwDump(entry)


def calls(**kw):
    return {"gateway:gw1": gateway(**kw), "call:c1": "gw1"}


def launcher(answer):
    client = AsyncMock()
    client.__aenter__.return_value = client
    if isinstance(answer, Exception):
        client.post.side_effect = answer
    else:
        response = Mock()
        response.json.return_value = answer
        client.post.return_value = response
    return client


class TestSignInInfo:
    def test_names_the_room_system_by_its_room_without_a_display_name(self, client):
        entry = proxy.gwDump({"gw_ip": "gw.example.org:443", "gw_state": "started", "room": "test-vcc", "peer_name": "",
                              "physical_room": "Room 2.09", "call_id": "c1", "call_for": ""})
        with patch.object(proxy, 'redisClient', FakeRedis({"gateway:gw1": entry, "call:c1": "gw1"})):
            response = client.get("/signin/info?gw_id=c1")
        assert response.json() == {"name": "Room 2.09", "room": "test-vcc"}

    def test_tells_the_room_system_and_the_room_to_any_origin(self, client):
        with patch.object(proxy, 'redisClient', FakeRedis(calls())):
            response = client.get("/signin/info?gw_id=c1")
        assert response.status_code == 200
        assert response.json() == {"name": "PCSS 026a", "room": "test-vcc"}
        assert response.headers["access-control-allow-origin"] == "*"

    @pytest.mark.parametrize("entries", [
        {}, calls(state="stopped"), calls(room=""), calls(call="c2"), {"gateway:gw1": gateway(call=None)},
    ])
    def test_knows_no_call_that_is_not_running_in_a_room(self, client, entries):
        with patch.object(proxy, 'redisClient', FakeRedis(entries)):
            response = client.get("/signin/info?gw_id=c1")
        assert response.status_code == 404
        assert response.headers["access-control-allow-origin"] == "*"


class TestSignIn:
    def post(self, client, redis, answer, body=None, origin=ORIGIN):
        client_mock = launcher(answer)
        with patch.object(proxy, 'redisClient', redis), \
                patch('deploy.proxyAPI.proxy.httpx.AsyncClient', return_value=client_mock):
            response = client.post("/signin", content=body if body is not None else f"gw_id=c1&token={TOKEN}",
                                   headers={"Content-Type": "application/x-www-form-urlencoded", "Origin": origin},
                                   follow_redirects=False)
        return response, client_mock

    def test_hands_the_token_and_the_origin_to_the_gateway_and_shows_the_remote_again(self, client):
        response, launcher_client = self.post(client, FakeRedis(calls()), {"status": "success", "data": {"ack": True, "signIn": True}})
        assert response.status_code == 303
        assert response.headers["location"] == "/interact?gwId=c1&signIn=ok"
        url = launcher_client.post.call_args.args[0]
        sent = launcher_client.post.call_args.kwargs["json"]
        assert url.endswith("gw.example.org:443/gateway/command")
        assert sent == {"gw_id": "gw1", "payload": {"command": "signIn", "param1": TOKEN, "param2": ORIGIN}}

    @pytest.mark.parametrize("answer", [
        {"status": "success", "data": {"ack": True, "signIn": False}}, {"status": "error"}, httpx.ConnectError("unreachable"),
    ])
    def test_says_so_when_the_room_system_takes_no_sign_in(self, client, answer):
        redis = FakeRedis(calls())
        response, _ = self.post(client, redis, answer)
        assert response.headers["location"] == "/interact?gwId=c1&signIn=failed"
        assert redis.values.get("codetries:testclient") == 1

    def test_a_call_that_is_gone_goes_to_pairing(self, client):
        response, launcher_client = self.post(client, FakeRedis(), {"data": {"signIn": True}})
        assert response.status_code == 303
        assert response.headers["location"] == "/pairing"
        launcher_client.post.assert_not_called()

    @pytest.mark.parametrize("entries", [calls(state="stopped"), calls(call="c2")])
    def test_a_call_that_is_over_takes_no_sign_in(self, client, entries):
        response, launcher_client = self.post(client, FakeRedis(entries), {"data": {"signIn": True}})
        assert response.headers["location"] == "/pairing"
        launcher_client.post.assert_not_called()

    def test_the_gateway_id_alone_takes_no_sign_in(self, client):
        response, launcher_client = self.post(client, FakeRedis(calls()), {"data": {"signIn": True}}, body=f"gw_id=gw1&token={TOKEN}")
        assert response.headers["location"] == "/pairing"
        launcher_client.post.assert_not_called()

    def test_too_many_failed_tries_are_refused_on_the_remote(self, client):
        redis = FakeRedis({**calls(), "codetries:testclient": proxy.codeTryLimit})
        response, launcher_client = self.post(client, redis, {"data": {"signIn": True}})
        assert response.status_code == 303
        assert response.headers["location"] == "/interact?gwId=c1&signIn=failed"
        launcher_client.post.assert_not_called()

    def test_command_takes_no_sign_in(self, client):
        client_mock = launcher({"data": {"signIn": True}})
        with patch.object(proxy, 'redisClient', FakeRedis(calls())),                 patch('deploy.proxyAPI.proxy.httpx.AsyncClient', return_value=client_mock):
            response = client.post("/command", json={"gw_id": "c1", "payload": {"command": "signIn", "param1": TOKEN, "param2": ORIGIN}})
        assert response.status_code == 403
        client_mock.request.assert_not_called()
        client_mock.post.assert_not_called()

    def test_the_token_is_not_printed(self, client, capsys):
        self.post(client, FakeRedis(calls()), {"data": {"signIn": True}})
        assert TOKEN not in capsys.readouterr().out
