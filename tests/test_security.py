from conftest import HDR, LOCAL, REMOTE


def test_health_and_spa_fallback(client_factory):
    c, ctx = client_factory()
    r = c.get("/api/health")
    assert r.status_code == 200 and r.json()["ok"]
    r = c.get("/library/some/route")
    assert r.status_code == 200 and "<div id=\"root\">" in r.text
    assert c.get("/api/nope").status_code == 404


def test_bad_host_is_rejected(client_factory):
    c, _ = client_factory(base="http://evil.example.com:8777")
    r = c.get("/api/health")
    assert r.status_code == 403


def test_cross_site_and_origin(client_factory):
    c, _ = client_factory()
    assert c.get("/api/settings", headers={"Sec-Fetch-Site": "cross-site"}).status_code == 403
    r = c.put("/api/settings", json={"ui": {"motion": "reduced"}},
              headers={**HDR, "Origin": "http://evil.example.com"})
    assert r.status_code == 403
    r = c.put("/api/settings", json={"ui": {"motion": "reduced"}},
              headers={**HDR, "Origin": "http://127.0.0.1:8777"})
    assert r.status_code == 200


def test_mutation_needs_header(client_factory):
    c, _ = client_factory()
    assert c.put("/api/settings", json={"ui": {"motion": "reduced"}}).status_code == 403
    assert c.put("/api/settings", json={"ui": {"motion": "reduced"}}, headers=HDR).status_code == 200


def test_remote_needs_code_and_local_only(client_factory, make_ctx):
    ctx = make_ctx(settings_patch={"lan": {"enabled": True}})
    local, _ = client_factory(addr=LOCAL, ctx=ctx)
    remote, _ = client_factory(addr=REMOTE, ctx=ctx, base="http://127.0.0.1:8777")
    # remote: allowed host header (127.0.0.1) but not authenticated
    assert remote.get("/api/settings").status_code == 401
    assert remote.get("/api/auth/state").json() == {"local": False, "authed": False,
                                                     "lan_enabled": True, "code_set": False}
    # no code yet -> login refused
    assert remote.post("/api/auth/login", json={"code": "1234"}, headers=HDR).status_code == 403
    # setting the code is local-only
    assert remote.post("/api/auth/code", json={"code": "2468"}, headers=HDR).status_code in (401, 403)
    assert local.post("/api/auth/code", json={"code": "2468"}, headers=HDR).status_code == 200
    assert remote.post("/api/auth/login", json={"code": "0000"}, headers=HDR).status_code == 401
    r = remote.post("/api/auth/login", json={"code": "2468"}, headers=HDR)
    assert r.status_code == 200
    assert remote.get("/api/settings").status_code == 200
    # remote may change ui settings but not comfy paths
    assert remote.put("/api/settings", json={"ui": {"density": "compact"}}, headers=HDR).status_code == 200
    assert remote.put("/api/settings", json={"comfy": {"url": "http://x"}}, headers=HDR).status_code == 403
    # secrets never leave the server
    s = local.get("/api/settings").json()
    assert "access_code_hash" not in s["lan"] and s["lan"]["code_set"] is True


def test_lan_disabled_blocks_remote(client_factory, make_ctx):
    ctx = make_ctx(settings_patch={"lan": {"enabled": False}})
    remote, _ = client_factory(addr=REMOTE, ctx=ctx)
    assert remote.get("/api/health").status_code == 403


def test_websocket_origin_checked(client_factory):
    import pytest
    from starlette.websockets import WebSocketDisconnect
    c, _ = client_factory()
    host = {"host": "127.0.0.1:8777"}   # the websocket test client otherwise sends "testserver"
    with c.websocket_connect("/api/ws", headers=host) as ws:
        hello = ws.receive_json()
        assert hello["t"] == "hello"
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/api/ws", headers={**host, "Origin": "http://evil.example.com"}) as ws:
            ws.receive_json()
    with pytest.raises(WebSocketDisconnect):
        with c.websocket_connect("/api/ws", headers={"host": "testserver"}) as ws:
            ws.receive_json()
