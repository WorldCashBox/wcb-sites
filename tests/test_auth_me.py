from tests.conftest import auth_cookie, auth_header, make_token


def test_auth_me_returns_principal(client):
    token = make_token(role="manager")
    response = client.get("/api/v1/auth/me", cookies=auth_cookie(token))
    assert response.status_code == 200
    body = response.json()
    assert body["sub"] == "user-1"
    assert body["org_id"] == "wcb"
    assert body["name"] == "Test User"
    assert body["email"] == "user@example.com"
    assert body["role"] == "manager"


def test_auth_me_requires_auth(client):
    response = client.get("/api/v1/auth/me")
    assert response.status_code == 401


def test_auth_logout_clears_cookies(client):
    token = make_token()
    response = client.post(
        "/api/v1/auth/logout",
        cookies=auth_cookie(token),
        headers=auth_header(token),
    )
    assert response.status_code == 200
    assert response.json() == {"ok": True}
    # Starlette may emit multiple set-cookie headers for access + refresh.
    set_cookies = response.headers.get_list("set-cookie")
    joined = "\n".join(set_cookies).lower()
    assert "wcb_access=" in joined
    assert "wcb_refresh=" in joined
