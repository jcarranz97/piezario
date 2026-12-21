from fastapi.testclient import TestClient

from tests.conftest import PASSWORD, auth


def login(client: TestClient, username: str, password: str = PASSWORD):
    return client.post(
        "/api/v1/auth/login", data={"username": username, "password": password}
    )


def test_login_with_username_or_email_any_case(client, make_user):
    make_user("ana")
    for login_name in ("ana", "ANA", "Ana@Example.Test"):
        response = login(client, login_name)
        assert response.status_code == 200, login_name
        assert response.json()["token_type"] == "bearer"


def test_token_from_login_works(client, make_user):
    make_user("ana")
    token = login(client, "ana").json()["access_token"]
    me = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert me.status_code == 200
    assert me.json()["username"] == "ana"
    assert me.json()["memberships"] == []


def test_wrong_password_and_unknown_user_look_the_same(client, make_user):
    make_user("ana")
    wrong = login(client, "ana", "nope-1234")
    unknown = login(client, "nobody", "nope-1234")
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json()["error"]["code"] == unknown.json()["error"]["code"]
    assert wrong.json()["error"]["code"] == "INVALID_CREDENTIALS"


def test_deactivated_user_cannot_log_in_or_use_old_token(client, make_user, db):
    user = make_user("ana")
    headers = auth(user)
    user.active = False
    db.flush()
    assert login(client, "ana").json()["error"]["code"] == "INACTIVE_USER"
    response = client.get("/api/v1/auth/me", headers=headers)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "INACTIVE_USER"


def test_missing_or_garbage_token(client):
    assert client.get("/api/v1/auth/me").status_code == 401
    response = client.get(
        "/api/v1/auth/me", headers={"Authorization": "Bearer not-a-jwt"}
    )
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "INVALID_TOKEN"


def test_login_rate_limited(client, make_user):
    make_user("ana")
    for _ in range(10):
        login(client, "ana", "wrong-pass-1")
    response = login(client, "ana")
    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"


def test_change_own_password(client, make_user):
    user = make_user("ana")
    url = "/api/v1/auth/me/password"
    bad = client.put(
        url,
        headers=auth(user),
        json={"current_password": "wrong-1", "new_password": "newpass-22"},
    )
    assert bad.json()["error"]["code"] == "WRONG_PASSWORD"
    weak = client.put(
        url,
        headers=auth(user),
        json={"current_password": PASSWORD, "new_password": "short"},
    )
    assert weak.json()["error"]["code"] == "WEAK_PASSWORD"
    ok = client.put(
        url,
        headers=auth(user),
        json={"current_password": PASSWORD, "new_password": "newpass-22"},
    )
    assert ok.status_code == 204
    assert login(client, "ana", "newpass-22").status_code == 200
    assert login(client, "ana").status_code == 401


def test_update_profile(client, make_user):
    user = make_user("ana")
    response = client.put(
        "/api/v1/users/me",
        headers=auth(user),
        json={"display_name": "  Ana  ", "preferred_locale": "en"},
    )
    assert response.status_code == 200
    assert response.json()["display_name"] == "Ana"
    assert response.json()["preferred_locale"] == "en"
    bad = client.put(
        "/api/v1/users/me", headers=auth(user), json={"preferred_locale": "fr"}
    )
    assert bad.status_code == 422
