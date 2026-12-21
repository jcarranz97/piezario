from sqlalchemy import select

from app.audit_log.models import AuditLog
from tests.conftest import auth


def create(client, admin, **overrides):
    body = {
        "username": "bea",
        "email": "bea@example.lan",
        "password": "first-pass-1",
    } | overrides
    return client.post("/api/v1/users", headers=auth(admin), json=body)


def test_admin_creates_user_and_it_is_audited(client, make_user, db):
    admin = make_user("root", admin=True)
    response = create(client, admin, username="Bea")
    assert response.status_code == 201
    body = response.json()
    assert body["username"] == "bea"
    assert body["role"] == "user"
    entry = db.scalar(select(AuditLog).where(AuditLog.action == "USER_CREATED"))
    assert entry is not None
    assert entry.actor_user_id == admin.id


def test_non_admin_cannot_manage_users(client, make_user):
    user = make_user("ana")
    response = create(client, user)
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "ADMIN_REQUIRED"
    assert client.get("/api/v1/users", headers=auth(user)).status_code == 403


def test_duplicates_and_policy(client, make_user):
    admin = make_user("root", admin=True)
    make_user("ana")
    assert create(client, admin, username="ANA").json()["error"]["code"] == (
        "USERNAME_TAKEN"
    )
    assert create(client, admin, email="Ana@example.test").json()["error"]["code"] == (
        "EMAIL_TAKEN"
    )
    assert create(client, admin, password="letters-only").json()["error"]["code"] == (
        "WEAK_PASSWORD"
    )
    for bad in ("no spaces", "ñandú", "a.b", "a--b", "-ana", "ab", "x" * 51):
        response = create(client, admin, username=bad, email=f"{len(bad)}@x.lan")
        assert response.status_code == 422, bad
        assert response.json()["error"]["details"]["errors"][0]["field"] == ("username")
    reserved = create(client, admin, username="settings")
    assert reserved.json()["error"]["code"] == "HANDLE_RESERVED"


def test_username_cannot_take_a_catalog_address(client, make_user):
    admin = make_user("root", admin=True)
    owner = make_user("ana")
    client.post(
        "/api/v1/catalogs",
        headers=auth(owner),
        json={"slug": "piezas", "name": "Piezas", "source_type": "hosted"},
    )
    response = create(client, admin, username="piezas")
    assert response.json()["error"]["code"] == "USERNAME_TAKEN"


def test_reset_password(client, make_user):
    admin = make_user("root", admin=True)
    ana = make_user("ana")
    response = client.post(
        f"/api/v1/users/{ana.id}/password",
        headers=auth(admin),
        json={"new_password": "reset-pass-9"},
    )
    assert response.status_code == 200
    login = client.post(
        "/api/v1/auth/login", data={"username": "ana", "password": "reset-pass-9"}
    )
    assert login.status_code == 200


def test_last_admin_cannot_be_demoted_or_deactivated(client, make_user):
    admin = make_user("root", admin=True)
    demote = client.put(
        f"/api/v1/users/{admin.id}/role", headers=auth(admin), json={"role": "user"}
    )
    assert demote.status_code == 403
    assert demote.json()["error"]["code"] == "LOCKOUT_PROTECTION"
    deactivate = client.post(
        f"/api/v1/users/{admin.id}/deactivate", headers=auth(admin)
    )
    assert deactivate.json()["error"]["code"] == "LOCKOUT_PROTECTION"


def test_second_admin_allows_demotion(client, make_user):
    admin = make_user("root", admin=True)
    other = make_user("root2", admin=True)
    response = client.put(
        f"/api/v1/users/{other.id}/role", headers=auth(admin), json={"role": "user"}
    )
    assert response.status_code == 200
    assert response.json()["role"] == "user"


def test_deactivate_and_reactivate(client, make_user):
    admin = make_user("root", admin=True)
    ana = make_user("ana")
    off = client.post(f"/api/v1/users/{ana.id}/deactivate", headers=auth(admin))
    assert off.json()["active"] is False
    on = client.post(f"/api/v1/users/{ana.id}/activate", headers=auth(admin))
    assert on.json()["active"] is True


def test_list_users(client, make_user):
    admin = make_user("root", admin=True)
    make_user("ana")
    make_user("zed", active=False)
    body = client.get("/api/v1/users", headers=auth(admin)).json()
    assert body["total"] == 3
    assert [u["username"] for u in body["items"]] == ["ana", "root", "zed"]
