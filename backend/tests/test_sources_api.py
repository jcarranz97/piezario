"""Linking a repository: owner only, token write-only (FR-039, FR-204/205)."""

import pytest
from sqlalchemy import select

from app.sources import git
from app.sources.exceptions import SourceTokenRequiredError
from app.sources.models import CatalogSource
from tests.conftest import auth

URL = "/api/v1/catalogs"


@pytest.fixture
def ls_remote(monkeypatch):
    calls = []

    def fake(url, branch, token):
        calls.append((url, branch, token))
        return "abc"

    monkeypatch.setattr(git, "ls_remote", fake)
    return calls


@pytest.fixture
def setup(client, make_user):
    owner, editor = make_user("ana"), make_user("bea")
    catalog = client.post(
        URL,
        headers=auth(owner),
        json={"slug": "piezas", "name": "Piezas", "source_type": "github"},
    ).json()
    client.post(
        f"{URL}/{catalog['id']}/members",
        headers=auth(owner),
        json={"username": "bea", "role": "editor"},
    )
    return owner, editor, catalog


def test_owner_links_and_the_token_never_comes_back(client, db, setup, ls_remote):
    owner, editor, catalog = setup
    url = f"{URL}/{catalog['id']}/source"
    body = {
        "repo_url": "git@github.com:owner/3d-catalog.git",
        "branch": "main",
        "token": "github_pat_secret",
        "sync_interval_minutes": 60,
    }
    saved = client.put(url, headers=auth(owner), json=body)
    assert saved.status_code == 200, saved.json()
    out = saved.json()
    assert out["repo_url"] == "https://github.com/owner/3d-catalog.git"
    assert out["repo_full_name"] == "owner/3d-catalog"
    assert out["has_token"] is True
    assert "github_pat_secret" not in saved.text
    assert ls_remote == [
        ("https://github.com/owner/3d-catalog.git", "main", "github_pat_secret")
    ]

    stored = db.scalar(select(CatalogSource))
    assert stored is not None
    assert stored.token_ciphertext is not None
    assert b"github_pat_secret" not in stored.token_ciphertext

    # Editors see the source and its status, never the token.
    seen = client.get(url, headers=auth(editor))
    assert seen.json()["has_token"] is True
    assert "github_pat_secret" not in seen.text

    # Saving without a token keeps it, and checks with the stored one.
    client.put(url, headers=auth(owner), json={**body, "token": None, "branch": "dev"})
    assert ls_remote[-1][2] == "github_pat_secret"
    # An empty token removes it.
    cleared = client.put(url, headers=auth(owner), json={**body, "token": ""})
    assert cleared.json()["has_token"] is False


def test_editors_cannot_link_or_change_the_token(client, setup, ls_remote):
    _, editor, catalog = setup
    response = client.put(
        f"{URL}/{catalog['id']}/source",
        headers=auth(editor),
        json={"repo_url": "https://github.com/owner/repo"},
    )
    assert response.json()["error"]["code"] == "NOT_CATALOG_OWNER"
    assert ls_remote == []


def test_editors_can_sync(client, setup, ls_remote):
    owner, editor, catalog = setup
    client.put(
        f"{URL}/{catalog['id']}/source",
        headers=auth(owner),
        json={"repo_url": "https://github.com/owner/repo"},
    )
    response = client.post(f"{URL}/{catalog['id']}/sync", headers=auth(editor))
    assert response.status_code == 202
    assert response.json()["status"] == "running"


def test_bad_addresses_and_refusals(client, setup, monkeypatch):
    owner, _, catalog = setup
    url = f"{URL}/{catalog['id']}/source"
    bad = client.put(
        url, headers=auth(owner), json={"repo_url": "https://gitlab.com/a/b"}
    )
    assert bad.json()["error"]["code"] == "REPO_URL_INVALID"

    def refuse(*_args):
        raise SourceTokenRequiredError

    monkeypatch.setattr(git, "ls_remote", refuse)
    private = client.put(
        url, headers=auth(owner), json={"repo_url": "https://github.com/a/b"}
    )
    assert private.status_code == 403
    assert private.json()["error"]["code"] == "SOURCE_TOKEN_REQUIRED"
    assert client.get(url, headers=auth(owner)).json() is None


def test_sync_without_a_source_and_on_hosted_catalogs(client, make_user, setup):
    owner, _, catalog = setup
    unlinked = client.post(f"{URL}/{catalog['id']}/sync", headers=auth(owner))
    assert unlinked.json()["error"]["code"] == "SOURCE_NOT_LINKED"
    hosted = client.post(
        URL,
        headers=auth(owner),
        json={"slug": "subidas", "name": "Subidas", "source_type": "hosted"},
    ).json()
    response = client.post(f"{URL}/{hosted['id']}/sync", headers=auth(owner))
    assert response.json()["error"]["code"] == "NOT_A_GITHUB_CATALOG"


def test_strangers_get_404(client, make_user, setup):
    _, _, catalog = setup
    eve = make_user("eve")
    assert (
        client.get(f"{URL}/{catalog['id']}/source", headers=auth(eve)).status_code
        == 404
    )
    assert (
        client.post(f"{URL}/{catalog['id']}/sync", headers=auth(eve)).status_code == 404
    )
