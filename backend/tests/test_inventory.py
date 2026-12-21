"""The inventory and rates: import, edit, compare, export.

FR-113 to FR-131, FR-291 and FR-292.
"""

from decimal import Decimal
from pathlib import Path

import pytest
import yaml
from sqlalchemy import select

from app.inventory import sections
from app.inventory.models import InventoryDiff
from app.users.models import User
from tests.conftest import auth
from tests.test_sync import do_sync

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
WEBP = b"RIFF\x10\x00\x00\x00WEBPVP8 " + b"pixels"

CATALOG_YAML = """\
models_dir: models
output_dirs: [out]
supply_images_dir: assets/supplies

# What a part costs.
cost:
  currency: "$"
  # Default spool price.
  filament_per_kg: 24.99
  filament_per_kg_by_type:
    PETG: 27.99
  failure_risk:
    low: 1.1
    medium: 1.3
    high: 1.7
  labor_per_hour: 20
  markup_percent: 50
  tax_percent: 8

filaments:
  - id: PLA Basic
    name: PLA Basic
    type: PLA
    price_per_kg: 12.99
    colors:
      - name: Jade White
        hex: "#ffffff"
      - Black

supplies:
  # Rings for keychains.
  - id: jump-ring
    name: Jump ring
    image: jump-ring.png
    purchases:
      - date: 2026-08-01
        url: https://shop.test/rings
        package_price: 20
        package_qty: 100
      - date: 2026-07-01
        package_price: 5
        package_qty: 10
      - date: 2026-06-01
        package_price: 4
        package_qty: 1
        use_for_price: false
  - id: bag
    name: Bag
    price: 0.04
  - id: bad-link
    name: Bad link
    purchases:
      - url: javascript:alert(1)
        package_price: 1
        package_qty: 1
"""


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


@pytest.fixture
def stocked(repo: Path) -> Path:
    (repo / "catalog.yaml").write_text(CATALOG_YAML)
    photo = repo / "assets/supplies/jump-ring.png"
    photo.parent.mkdir(parents=True)
    photo.write_bytes(PNG)
    return repo


def url(catalog, rest: str) -> str:
    return f"/api/v1/catalogs/{catalog.id}/{rest}"


def test_parsing_follows_the_desktop_reader() -> None:
    parsed = sections.parse(yaml.safe_load(CATALOG_YAML))
    assert sections.kebab("PLA Basic") == "pla-basic"
    assert sections.kebab("Imanes pequeños") == "imanes-pequenos"
    pla = parsed.filaments["pla-basic"]  # type: ignore[index]
    assert pla["material"] == "PLA"  # legacy `type:` key
    assert pla["colors"] == [
        {"name": "Jade White", "hex": "#ffffff"},
        {"name": "Black", "hex": None},
    ]
    bag = parsed.supplies["bag"]  # type: ignore[index]
    assert bag["purchases"] == [  # the legacy flat form (FR-121)
        {
            "date": None,
            "url": None,
            "notes": None,
            "package_price": 0.04,
            "package_quantity": 1.0,
            "counts_toward_price": True,
        }
    ]
    assert parsed.supplies["bad-link"]["purchases"][0]["url"] is None  # type: ignore[index]
    assert any("http(s)" in w for w in parsed.warnings)  # FR-120
    malformed = sections.parse({"supplies": {"not": "a list"}})
    assert malformed.supplies is None
    assert malformed.warnings


def test_the_first_sync_imports_and_prices_by_quantity(client, db, gh_catalog, stocked):
    run = do_sync(db, gh_catalog, stocked)
    assert run.stats["inventory_imported"] == 1
    assert run.stats["inventory_differences"] == 0
    headers = auth(ana(db))

    rates = client.get(url(gh_catalog, "cost-settings"), headers=headers).json()
    assert rates["seeded"] is True
    assert Decimal(rates["filament_per_kg"]) == Decimal("24.99")
    assert rates["filament_per_kg_by_type"] == {"PETG": "27.99"}

    supplies = {
        s["key"]: s
        for s in client.get(url(gh_catalog, "supplies"), headers=headers).json()
    }
    ring = supplies["jump-ring"]
    # $25 over 110, not the 35 cents an average of rates gives (FR-118).
    assert round(Decimal(ring["unit_price"]), 4) == Decimal("0.2273")
    assert [p["purchased_on"] for p in ring["purchases"]] == [
        "2026-08-01",
        "2026-07-01",
        "2026-06-01",
    ]
    assert ring["photo_hash"]
    assert Decimal(supplies["bag"]["unit_price"]) == Decimal("0.04")
    photo = client.get(url(gh_catalog, "supplies/jump-ring/photo"), headers=headers)
    assert (photo.status_code, photo.content) == (200, PNG)
    assert photo.headers["content-type"] == "image/png"


def test_later_syncs_compare_and_never_overwrite(client, db, gh_catalog, stocked):
    do_sync(db, gh_catalog, stocked)
    headers = auth(ana(db))
    # The web edits a rate and adds a supply; the file changes a filament.
    rates = client.get(url(gh_catalog, "cost-settings"), headers=headers).json()
    rates["markup_percent"] = "70"
    assert (
        client.put(
            url(gh_catalog, "cost-settings"), headers=headers, json=rates
        ).status_code
        == 200
    )
    created = client.post(
        url(gh_catalog, "supplies"),
        headers=headers,
        json={"name": "Glue Stick", "purchases": [{"package_price": 3}]},
    )
    assert created.json()["key"] == "glue-stick"
    (stocked / "catalog.yaml").write_text(
        CATALOG_YAML.replace("price_per_kg: 12.99", "price_per_kg: 14.5")
    )

    run = do_sync(db, gh_catalog, stocked)
    assert run.stats["inventory_imported"] == 0
    review = client.get(
        url(gh_catalog, "inventory/differences"), headers=headers
    ).json()
    found = {
        (d["section"], d["item_key"], d["field"], d["kind"]): d
        for d in review["differences"]
    }
    assert set(found) == {
        ("cost", "", "markup_percent", "changed"),
        ("filaments", "pla-basic", "price_per_kg", "changed"),
        ("supplies", "glue-stick", "", "only_in_web"),
    }
    # Nothing was applied: the web's values stand.
    filament = client.get(url(gh_catalog, "filaments"), headers=headers).json()[0]
    assert Decimal(filament["price_per_kg"]) == Decimal("12.99")

    price = found[("filaments", "pla-basic", "price_per_kg", "changed")]
    markup = found[("cost", "", "markup_percent", "changed")]
    assert (
        client.post(
            f"/api/v1/inventory-diffs/{price['id']}/take-file", headers=headers
        ).status_code
        == 204
    )
    assert (
        client.post(
            f"/api/v1/inventory-diffs/{markup['id']}/keep-web", headers=headers
        ).status_code
        == 204
    )
    filament = client.get(url(gh_catalog, "filaments"), headers=headers).json()[0]
    assert Decimal(filament["price_per_kg"]) == Decimal("14.5")

    # A kept difference stays listed, through a sync, until the two agree.
    do_sync(db, gh_catalog, stocked)
    left = client.get(url(gh_catalog, "inventory/differences"), headers=headers).json()
    kept = [d for d in left["differences"] if d["field"] == "markup_percent"]
    assert kept
    assert kept[0]["kept"] is True
    rates["markup_percent"] = "50"
    client.put(url(gh_catalog, "cost-settings"), headers=headers, json=rates)
    left = client.get(url(gh_catalog, "inventory/differences"), headers=headers).json()
    assert [d["field"] for d in left["differences"]] == [""]  # glue-stick only


def test_the_export_keeps_comments_and_clears_the_differences(
    client, db, gh_catalog, stocked
):
    do_sync(db, gh_catalog, stocked)
    headers = auth(ana(db))
    client.patch(
        url(gh_catalog, "filaments/pla-basic"), headers=headers, json={"brand": "Acme"}
    )
    client.post(
        url(gh_catalog, "supplies/bag/purchases"),
        headers=headers,
        json={
            "purchased_on": "2026-12-01",
            "package_price": 5,
            "package_quantity": 100,
        },
    )
    client.delete(url(gh_catalog, "supplies/bad-link"), headers=headers)
    exported = client.get(url(gh_catalog, "inventory/catalog.yaml"), headers=headers)
    assert exported.status_code == 200
    text = exported.text
    assert "# What a part costs." in text
    assert "# Default spool price." in text
    assert "# Rings for keychains." in text
    assert "models_dir: models" in text
    assert "brand: Acme" in text
    assert "bad-link" not in text
    assert "type: PLA" not in text  # legacy key rewritten as material

    (stocked / "catalog.yaml").write_text(text)
    run = do_sync(db, gh_catalog, stocked)
    assert run.stats["inventory_differences"] == 0


def test_edits_validate_and_photos_replace(client, db, gh_catalog, stocked):
    do_sync(db, gh_catalog, stocked)
    headers = auth(ana(db))
    bad = client.post(
        url(gh_catalog, "supplies/bag/purchases"),
        headers=headers,
        json={"url": "javascript:alert(1)", "package_price": 1},
    )
    assert bad.json()["error"]["code"] == "PURCHASE_URL_INVALID"
    dup = client.post(
        url(gh_catalog, "filaments"), headers=headers, json={"name": "PLA basic"}
    )
    assert dup.json()["error"]["code"] == "INVENTORY_KEY_EXISTS"
    nocolor = client.post(
        url(gh_catalog, "filaments"),
        headers=headers,
        json={"name": "TPU", "colors": [{"name": " "}]},
    )
    assert nocolor.status_code == 422

    photo_url = url(gh_catalog, "supplies/jump-ring/photo")
    not_image = client.put(photo_url, headers=headers, content=b"<svg/>")
    assert not_image.json()["error"]["code"] == "SUPPLY_PHOTO_INVALID"
    replaced = client.put(photo_url, headers=headers, content=WEBP)
    assert replaced.status_code == 200
    got = client.get(photo_url, headers=headers)
    assert (got.content, got.headers["content-type"]) == (WEBP, "image/webp")
    assert (
        client.delete(
            url(gh_catalog, "supplies/jump-ring"), headers=headers
        ).status_code
        == 204
    )
    assert client.get(photo_url, headers=headers).status_code == 404


def test_members_only_and_hosted_upload(client, db, make_user, gh_catalog):
    owner = ana(db)
    stranger = make_user("eve")
    assert (
        client.get(url(gh_catalog, "supplies"), headers=auth(stranger)).status_code
        == 404
    )
    unseeded = client.get(url(gh_catalog, "cost-settings"), headers=auth(owner)).json()
    assert (unseeded["seeded"], unseeded["failure_risk_medium"]) == (False, "1.3")

    upload = client.post(
        url(gh_catalog, "inventory/import"), headers=auth(owner), content=CATALOG_YAML
    )
    assert upload.json()["error"]["code"] == "NOT_A_HOSTED_CATALOG"
    hosted = client.post(
        "/api/v1/catalogs",
        headers=auth(owner),
        json={"slug": "subidas", "name": "Subidas", "source_type": "hosted"},
    ).json()
    first = client.post(
        f"/api/v1/catalogs/{hosted['id']}/inventory/import",
        headers=auth(owner),
        content=CATALOG_YAML,
    ).json()
    assert (first["imported"], first["differences"]) == (True, 0)
    again = client.post(
        f"/api/v1/catalogs/{hosted['id']}/inventory/import",
        headers=auth(owner),
        content=CATALOG_YAML.replace("markup_percent: 50", "markup_percent: 60"),
    ).json()
    assert (again["imported"], again["differences"]) == (False, 1)
    assert (
        db.scalar(
            select(InventoryDiff).where(InventoryDiff.catalog_id == hosted["id"])
        ).field
        == "markup_percent"
    )
