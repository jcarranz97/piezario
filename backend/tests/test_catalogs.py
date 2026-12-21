import pytest
from sqlalchemy import select

from app.audit_log.models import AuditLog
from tests.conftest import auth

URL = "/api/v1/catalogs"


@pytest.fixture
def owner(make_user):
    return make_user("ana")


@pytest.fixture
def catalog(client, owner):
    response = client.post(
        URL,
        headers=auth(owner),
        json={"slug": "piezas", "name": "Piezas", "source_type": "github"},
    )
    assert response.status_code == 201, response.text
    return response.json()


def add(client, owner, catalog, username, role="editor"):
    return client.post(
        f"{URL}/{catalog['id']}/members",
        headers=auth(owner),
        json={"username": username, "role": role},
    )


def test_create_makes_caller_owner(client, owner, catalog, db):
    assert catalog["my_role"] == "owner"
    assert catalog["member_count"] == 1
    assert catalog["exclude"] == [
        "node_modules",
        "__pycache__",
        "venv",
        "build",
        "dist",
    ]
    me = client.get("/api/v1/auth/me", headers=auth(owner)).json()
    assert [m["slug"] for m in me["memberships"]] == ["piezas"]
    assert db.scalar(select(AuditLog).where(AuditLog.action == "CATALOG_CREATED"))


@pytest.mark.parametrize(
    ("slug", "code"),
    [
        ("piezas", "CATALOG_SLUG_TAKEN"),
        ("settings", "HANDLE_RESERVED"),
        ("ana", "CATALOG_SLUG_TAKEN"),  # a username: one namespace
    ],
)
def test_slug_rules(client, owner, catalog, slug, code):
    response = client.post(
        URL,
        headers=auth(owner),
        json={"slug": slug, "name": "X", "source_type": "hosted"},
    )
    assert response.json()["error"]["code"] == code


def test_bad_slug_shape(client, owner):
    for slug in ("-edge", "edge-", "a--b", "a_-b", "UPPER CASE", "ab", "a" * 51, ""):
        response = client.post(
            URL,
            headers=auth(owner),
            json={"slug": slug, "name": "X", "source_type": "hosted"},
        )
        assert response.status_code == 422, slug


def test_non_member_gets_404_everywhere(client, make_user, catalog):
    stranger = make_user("eve")
    admin = make_user("root", admin=True)
    cid = catalog["id"]
    for who in (stranger, admin):
        h = auth(who)
        assert client.get(f"{URL}/{cid}", headers=h).status_code == 404
        assert client.get(f"{URL}/by-slug/piezas", headers=h).status_code == 404
        assert client.get(f"{URL}/{cid}/members", headers=h).status_code == 404
        assert client.patch(
            f"{URL}/{cid}", headers=h, json={"name": "Y"}
        ).status_code == (404)
        assert client.delete(f"{URL}/{cid}", headers=h).status_code == 404
        assert client.get(f"{URL}/{cid}/audit", headers=h).status_code == 404
    # A real 404 and a non-member 404 are indistinguishable.
    missing = client.get(f"{URL}/by-slug/nope", headers=auth(stranger)).json()
    hidden = client.get(f"{URL}/by-slug/piezas", headers=auth(stranger)).json()
    assert missing["error"]["code"] == hidden["error"]["code"] == "CATALOG_NOT_FOUND"


def test_editor_sees_and_edits_but_cannot_manage(client, make_user, owner, catalog):
    bea = make_user("bea")
    make_user("cy")
    assert add(client, owner, catalog, "bea").status_code == 201
    cid = catalog["id"]
    h = auth(bea)

    assert client.get(f"{URL}/by-slug/piezas", headers=h).json()["my_role"] == "editor"
    edited = client.patch(
        f"{URL}/{cid}", headers=h, json={"name": "Piezas MX", "exclude": ["out/", "x"]}
    )
    assert edited.status_code == 422  # "out/" is not a folder name
    edited = client.patch(f"{URL}/{cid}", headers=h, json={"name": "Piezas MX"})
    assert edited.json()["name"] == "Piezas MX"

    for response in (
        add(client, bea, catalog, "cy"),
        client.delete(f"{URL}/{cid}", headers=h),
        client.delete(f"{URL}/{cid}/members/{owner.id}", headers=h),
    ):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "NOT_CATALOG_OWNER"


def test_member_rules(client, make_user, owner, catalog):
    bea = make_user("bea")
    make_user("off", active=False)
    assert add(client, owner, catalog, "BEA").status_code == 201
    assert add(client, owner, catalog, "bea").json()["error"]["code"] == (
        "ALREADY_MEMBER"
    )
    assert add(client, owner, catalog, "ghost").json()["error"]["code"] == (
        "USER_NOT_FOUND"
    )
    assert add(client, owner, catalog, "off").json()["error"]["code"] == (
        "USER_NOT_FOUND"
    )
    members = client.get(f"{URL}/{catalog['id']}/members", headers=auth(bea)).json()
    assert [(m["username"], m["role"]) for m in members] == [
        ("ana", "owner"),
        ("bea", "editor"),
    ]


def test_last_owner_is_kept(client, make_user, owner, catalog):
    cid = catalog["id"]
    h = auth(owner)
    demote = client.patch(
        f"{URL}/{cid}/members/{owner.id}", headers=h, json={"role": "editor"}
    )
    assert demote.json()["error"]["code"] == "LAST_OWNER"
    leave = client.delete(f"{URL}/{cid}/members/{owner.id}", headers=h)
    assert leave.json()["error"]["code"] == "LAST_OWNER"

    bea = make_user("bea")
    add(client, owner, catalog, "bea", role="owner")
    leave = client.delete(f"{URL}/{cid}/members/{owner.id}", headers=h)
    assert leave.status_code == 204
    assert client.get(f"{URL}/{cid}", headers=h).status_code == 404
    assert client.get(f"{URL}/{cid}", headers=auth(bea)).status_code == 200


def test_promote_then_demote(client, make_user, owner, catalog):
    bea = make_user("bea")
    add(client, owner, catalog, "bea")
    cid = catalog["id"]
    up = client.patch(
        f"{URL}/{cid}/members/{bea.id}", headers=auth(owner), json={"role": "owner"}
    )
    assert up.json()["role"] == "owner"
    down = client.patch(
        f"{URL}/{cid}/members/{owner.id}", headers=auth(bea), json={"role": "editor"}
    )
    assert down.json()["role"] == "editor"


def test_soft_delete_frees_slug(client, owner, catalog, db):
    cid = catalog["id"]
    assert client.delete(f"{URL}/{cid}", headers=auth(owner)).status_code == 204
    assert client.get(f"{URL}/{cid}", headers=auth(owner)).status_code == 404
    assert client.get(URL, headers=auth(owner)).json() == []
    again = client.post(
        URL,
        headers=auth(owner),
        json={"slug": "piezas", "name": "Piezas 2", "source_type": "hosted"},
    )
    assert again.status_code == 201
    assert db.scalar(select(AuditLog).where(AuditLog.action == "CATALOG_DELETED"))


def test_audit_feed(client, make_user, owner, catalog):
    make_user("bea")
    add(client, owner, catalog, "bea")
    entries = client.get(f"{URL}/{catalog['id']}/audit", headers=auth(owner)).json()
    assert [e["action"] for e in entries] == ["MEMBER_ADDED", "CATALOG_CREATED"]
    assert entries[0]["actor"] == "ana"
    assert entries[0]["channel"] == "web"


def test_member_candidates(client, make_user, owner, catalog, db):
    make_user("bea")
    make_user("beto")
    make_user("bernal", active=False)
    zoe = make_user("zoe")
    zoe.display_name = "Zoe Beltrán"
    make_user("b_x")
    db.flush()
    add(client, owner, catalog, "beto")
    url = f"{URL}/{catalog['id']}/member-candidates"

    names = [
        c["username"]
        for c in client.get(url, headers=auth(owner), params={"q": "BE"}).json()
    ]
    # Prefix matches first; zoe by display name; beto is a member; bernal is off.
    assert names == ["bea", "zoe"]
    assert (
        "email"
        not in client.get(url, headers=auth(owner), params={"q": "bea"}).json()[0]
    )
    # "_" is literal, not a LIKE wildcard.
    assert [
        c["username"]
        for c in client.get(url, headers=auth(owner), params={"q": "b_"}).json()
    ] == ["b_x"]
    assert client.get(url, headers=auth(owner), params={"q": " "}).json() == []


def test_member_candidates_owner_only(client, make_user, owner, catalog):
    bea = make_user("bea")
    stranger = make_user("eve")
    add(client, owner, catalog, "bea")
    url = f"{URL}/{catalog['id']}/member-candidates"
    editor = client.get(url, headers=auth(bea), params={"q": "e"})
    assert editor.json()["error"]["code"] == "NOT_CATALOG_OWNER"
    assert client.get(url, headers=auth(stranger), params={"q": "e"}).status_code == 404
