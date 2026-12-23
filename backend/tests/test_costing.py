"""The pricing engine and the cost card (FR-122, FR-128, FR-132 to FR-144)."""

import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import select

from app.costing import engine, kits, service
from app.costing.service import batch_of, parse_lines
from app.inventory import store as inventory
from app.projects import components
from app.projects.models import (
    Project,
    ProjectComponent,
    ProjectFile,
    ProjectPathHistory,
)
from app.slices.models import SliceSummary
from app.users.models import User
from tests.conftest import auth, write
from tests.test_inventory import CATALOG_YAML
from tests.test_sync import do_sync, live

D = Decimal

RATES = engine.Rates(
    filament_per_kg=D(20),
    filament_per_kg_by_type={"PETG": D(30)},
    printer_price=D(900),
    maintenance_cost=D(100),
    lifespan_hours=D(1000),  # 1.00 an hour
    power_watts=D(100),
    electricity_per_kwh=D(2),  # 0.20 an hour
    markup_percent=D(50),
    tax_percent=D(8),
)


def plate(batch: str | None = None, **kw) -> engine.PrintFile:
    defaults = {"grams": D(100), "seconds": 3600, "materials": ()}
    defaults.update(kw)
    name = f"out/{batch}/plate.3mf" if batch else "out/plate.3mf"
    return engine.PrintFile(file_id=name, rel_path=name, batch=batch, **defaults)


def test_a_part_is_landed_then_marked_up_then_taxed() -> None:
    cost = engine.compute(
        engine.Project(
            files=(plate(),),
            supplies=(engine.Line("ring", D(2), "Ring", None, D("0.5")),),
            labor_minutes=D(30),
            yield_units=2,
        ),
        RATES,
    )
    assert cost is not None
    (g,) = cost.groups
    assert cost.machine is not None
    assert cost.machine.per_hour == D("1.56")  # (1.00 + 0.20) x 1.3
    assert g.filament == D("1.3")  # 0.1 kg x 20 x 1.3 / 2
    assert g.machine == D("0.78")  # 1 h x 1.56 / 2
    assert g.supplies == D(1)  # never divided by the yield
    assert g.labor == D(10)  # per part: not divided either
    assert g.landed == D("13.08")
    assert g.profit == D("6.54")
    assert g.total == D("19.62")
    assert g.tax == D("1.5696")
    assert g.price == D("21.1896")
    assert (g.packaging, g.shipping, g.components) == (None, None, None)  # FR-144

    solved = engine.back_solve(g, D("21.1896"))
    assert solved is not None
    assert solved.markup_percent == D(50)


def test_each_material_is_priced_at_its_own_rate() -> None:
    f = plate(
        materials=(
            engine.SliceMaterial("PLA", D(20)),
            engine.SliceMaterial("petg", D(10)),
        ),
        seconds=None,
    )
    cost = engine.compute(engine.Project(files=(f,)), RATES)
    assert cost is not None
    (g,) = cost.groups
    assert g.filament == D("0.91")  # 0.02x20x1.3 + 0.01x30x1.3
    # PLA 0.52, then PETG 0.39: the costliest first.
    assert [m.type for m in g.files[0].materials] == ["PLA", "petg"]
    cheap_first = plate(
        materials=(
            engine.SliceMaterial("PLA", D(1)),
            engine.SliceMaterial("PLA", D(9)),
        )
    )
    by_cost = engine.compute(engine.Project(files=(cheap_first,)), RATES)
    assert by_cost is not None
    assert [m.grams for m in by_cost.groups[0].files[0].materials] == [D(9), D(1)]
    assert g.machine is None
    # A chosen filament's own price wins over the table (FR-115).
    chosen = engine.compute(engine.Project(files=(f,), filament_per_kg=D(10)), RATES)
    assert chosen is not None
    assert chosen.groups[0].filament == D("0.39")


def test_plate_labor_divides_by_the_yield() -> None:
    cost = engine.compute(
        engine.Project(labor_minutes=D(60), labor_basis="plate", yield_units=4),
        engine.Rates(),
    )
    assert cost is not None
    assert cost.groups[0].labor == D(5)  # 20 an hour by default (FR-131)


def test_the_discount_comes_out_of_the_margin() -> None:
    m = engine.margins(
        D(100),
        markup_percent=D(50),
        discount_percent=D(10),
        tax_percent=None,
        components=engine.Components(),
    )
    assert (m["discount"], m["profit"], m["total"]) == (D(15), D(35), D(135))
    deep = engine.margins(
        D(100),
        markup_percent=D(10),
        discount_percent=D(50),
        tax_percent=None,
        components=engine.Components(),
    )
    assert deep["profit"] == D(-45)  # below cost, shown as such


def test_a_target_price_keeps_a_parts_discount() -> None:
    cost = engine.compute(
        engine.Project(
            supplies=(engine.Line("x", D(1), "X", None, D(100)),),
            discount_percent=D(10),
        ),
        engine.Rates(markup_percent=D(20)),
    )
    assert cost is not None
    solved = engine.back_solve(cost.groups[0], D(135))
    assert solved is not None
    assert (solved.kind, solved.markup_percent) == ("markup", D(50))


def test_batches_and_nothing_to_price() -> None:
    cost = engine.compute(
        engine.Project(files=(plate("order-1"), plate(), plate("order-1"))),
        RATES,
    )
    assert cost is not None
    assert [(g.name, len(g.files)) for g in cost.groups] == [
        ("Estimate", 1),
        ("order-1", 2),
    ]
    assert engine.compute(engine.Project(), RATES) is None
    # Supplies alone still make a card, under the Estimate.
    only = engine.compute(
        engine.Project(supplies=(engine.Line("gone", D(1)),)), engine.Rates()
    )
    assert only is not None
    assert only.unresolved == ("gone",)


def test_frontmatter_lines_and_batches() -> None:
    assert parse_lines(
        [
            {"item": "Jump-Ring", "qty": 2},
            {"name": "jump-ring"},
            {"item": "bag", "qty": 0},
            "junk",
        ]
    ) == [("jump-ring", D(3))]
    assert batch_of("out/plate.3mf") is None
    assert batch_of("out/order-1/plate.3mf") == "order-1"


# --------------------------------------------------------------------------
# The API.
# --------------------------------------------------------------------------

README = """\
---
title: Ysisi nametag
materials: [PLA]
labor_minutes: 6
supplies:
  - item: jump-ring
    qty: 2
packaging:
  - item: bag
  - item: missing-box
{extra}---

A tag.
"""


def ana(db) -> User:
    user = db.scalar(select(User).where(User.username == "ana"))
    assert user is not None
    return user


@pytest.fixture
def priced(repo: Path) -> Path:
    (repo / "catalog.yaml").write_text(CATALOG_YAML)
    write(repo, "models/keychains/ysisi/README.md", README.format(extra=""))
    return repo


def sliced(db, project: Project) -> None:
    f = db.scalar(
        select(ProjectFile).where(
            ProjectFile.project_id == project.id,
            ProjectFile.rel_path == "out/plate.3mf",
        )
    )
    assert f is not None
    db.add(
        SliceSummary(
            project_file_id=f.id,
            content_hash=f.content_hash,
            sliced=True,
            plates=1,
            grams=D(50),
            seconds=1800,
            filaments=[{"slot": 1, "type": "PLA", "grams": 50, "color": "#F5C542"}],
        )
    )
    db.flush()


def test_the_cost_card_and_a_target_price(client, db, gh_catalog, priced):
    do_sync(db, gh_catalog, priced)
    project = live(db, gh_catalog)["keychains/ysisi"]
    sliced(db, project)
    headers = auth(ana(db))
    url = f"/api/v1/projects/{project.id}"

    card = client.get(f"{url}/cost", headers=headers).json()
    assert card["filament_key"] == "pla-basic"  # matches the project's PLA
    assert card["groups"][0]["files"][0]["materials"][0]["color"] == "#F5C542"
    (g,) = card["groups"]
    # 0.05 kg x 12.99 x 1.3; no machine rate configured.
    assert D(g["rows"]["filament"]) == D("0.84435")
    assert g["rows"]["machine"] is None
    # 2 x (20 + 5) / 110, by quantity (FR-119)
    assert D(g["rows"]["supplies"]).quantize(D("0.0001")) == D("0.4545")
    assert D(g["rows"]["packaging"]) == D("0.04")
    assert D(g["rows"]["labor"]) == D(2)
    assert card["unresolved_supplies"] == ["missing-box"]
    assert card["pricing"]["markup"] == "catalog"
    assert [ln["key"] for ln in card["lines"]] == ["jump-ring", "bag", "missing-box"]
    by_table = client.get(
        f"{url}/cost", params={"filament_key": "nope"}, headers=headers
    ).json()
    assert D(by_table["groups"][0]["rows"]["filament"]) == D("1.62435")  # 24.99/kg

    # FR-142: a GitHub project's README is the repository's; the web keeps it.
    r = client.put(f"{url}/pricing", headers=headers, json={"target_price": "10"})
    assert r.status_code == 200, r.json()
    g = r.json()["groups"][0]
    assert D(g["price"]).quantize(D("0.01")) == D("10.00")
    assert r.json()["pricing"]["markup"] == "web"
    db.refresh(project)
    markup = D(project.web_pricing["markup_percent"])
    assert project.markup_percent is None

    diffs = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/pricing-differences", headers=headers
    ).json()
    assert [(d["path"], d["field"]) for d in diffs] == [
        ("keychains/ysisi", "markup_percent")
    ]

    # A sync never overwrites it; once the README agrees it is settled.
    do_sync(db, gh_catalog, priced)
    db.refresh(project)
    assert "markup_percent" in project.web_pricing
    write(
        priced,
        "models/keychains/ysisi/README.md",
        README.format(extra=f"markup_percent: {markup}\n"),
    )
    do_sync(db, gh_catalog, priced)
    db.refresh(project)
    assert project.web_pricing == {}
    assert project.markup_percent == markup

    # FR-122: the supply lists who uses it.
    uses = client.get(
        f"/api/v1/catalogs/{gh_catalog.id}/supplies/jump-ring/uses", headers=headers
    ).json()
    assert [(u["path"], u["kind"], D(u["quantity"])) for u in uses] == [
        ("keychains/ysisi", "supply", D(2))
    ]


def test_nothing_to_price_and_members_only(client, db, gh_catalog, priced, make_user):
    do_sync(db, gh_catalog, priced)
    leaf = live(db, gh_catalog)["stamps/leaf"]
    headers = auth(ana(db))
    assert (
        client.get(f"/api/v1/projects/{leaf.id}/cost", headers=headers).status_code
        == 204
    )
    r = client.put(
        f"/api/v1/projects/{leaf.id}/pricing",
        headers=headers,
        json={"target_price": "5"},
    )
    assert r.json()["error"]["code"] == "NOTHING_TO_PRICE"
    stranger = auth(make_user("eve"))
    assert (
        client.get(f"/api/v1/projects/{leaf.id}/cost", headers=stranger).status_code
        == 404
    )


def test_a_server_project_saves_the_price_in_its_readme(client, db, gh_catalog, priced):
    do_sync(db, gh_catalog, priced)
    headers = auth(ana(db))
    p = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/projects",
        headers=headers,
        json={"path": "keychains/web-tag"},
    ).json()
    # The project itself; the answer is its first change, not released yet.
    p["id"] = p["origin_id"]
    readme = client.get(f"/api/v1/projects/{p['id']}/readme", headers=headers).json()
    readme["other_yaml"] = "labor_minutes: 30\n"
    client.put(f"/api/v1/projects/{p['id']}/readme", headers=headers, json=readme)

    r = client.put(
        f"/api/v1/projects/{p['id']}/pricing",
        headers=headers,
        json={"markup_percent": "75", "discount_percent": "5"},
    )
    assert r.status_code == 200, r.json()
    assert r.json()["pricing"]["markup"] == "readme"
    saved = client.get(f"/api/v1/projects/{p['id']}/readme", headers=headers).json()
    assert "markup_percent: 75.0" in saved["other_yaml"]
    assert "discount_percent: 5.0" in saved["other_yaml"]
    project = db.get(Project, p["id"])
    assert project is not None
    assert project.web_pricing == {}
    # A price is a change like any other: nobody gets it until released.
    assert (r.json()["change"], project.head, project.released_change) == (3, 3, None)


# --------------------------------------------------------------------------
# Kits.
# --------------------------------------------------------------------------

KIT = """\
---
title: Tag kit
labor_minutes: 12
packaging:
  - item: bag
components:
  - model: keychains/ysisi
    qty: 3
  - model: stamps/leaf
    include: []
  - model: keychains/gone
  - model: Keychains/Ysisi
    qty: 2
    include: [packaging]
---
"""


@pytest.fixture
def kitted(priced: Path) -> Path:
    write(priced, "models/kits/tags/README.md", KIT)
    write(priced, "models/kits/a/README.md", "---\ncomponents: [kits/b]\n---\n")
    write(
        priced,
        "models/kits/b/README.md",
        "---\ncomponents: [kits/a, keychains/ysisi]\n---\n",
    )
    write(priced, "models/kits/self/README.md", "---\ncomponents: [kits/self]\n---\n")
    return priced


def card_of(client, db, project: Project) -> dict:
    r = client.get(f"/api/v1/projects/{project.id}/cost", headers=auth(ana(db)))
    assert r.status_code == 200, r.text
    return r.json()


def test_a_kit_prices_its_components_with_their_own_margins(
    client, db, gh_catalog, kitted
):
    do_sync(db, gh_catalog, kitted)
    projects = live(db, gh_catalog)
    sliced(db, projects["keychains/ysisi"])
    kit = card_of(client, db, projects["kits/tags"])
    part = card_of(client, db, projects["keychains/ysisi"])["groups"][0]

    lines = {ln["reference"]: ln for ln in kit["components"]}
    # FR-097: the two ysisi lines merge, quantities summed, includes joined.
    ysisi = lines["keychains/ysisi"]
    assert (ysisi["quantity"], ysisi["include"]) == (
        5,
        ["supplies", "labor", "packaging"],
    )
    # Everything ysisi's own card counts, so the same unit cost and margin.
    assert D(ysisi["unit_cost"]) == D(part["landed"])
    assert D(ysisi["unit_profit"]) == D(part["profit"])
    assert ysisi["issue"] is None
    assert lines["stamps/leaf"]["issue"] == "unpriceable"  # print-only, no print
    assert lines["keychains/gone"]["issue"] == "missing"  # FR-099
    assert lines["keychains/gone"]["project_id"] is None

    (g,) = kit["groups"]
    components_cost = D(ysisi["line_cost"])
    assert D(g["rows"]["components"]) == components_cost
    assert D(g["landed"]) == D(g["own_landed"]) + components_cost
    # Own markup (catalog's 50%) on what the kit adds, plus the parts' margins.
    assert D(g["profit"]) == D(g["own_landed"]) * D("0.5") + D(ysisi["line_profit"])
    assert "kit" in projects["kits/tags"].capabilities  # FR-102
    assert "NO_SLICED_OUTPUT" not in kit["notes"]

    # A self-reference is dropped; a longer loop still prices.
    assert card_of(client, db, projects["kits/b"])["components"][0]["issue"] is None
    rows = db.scalars(
        select(ProjectComponent).where(
            ProjectComponent.parent_project_id == projects["kits/self"].id
        )
    ).all()
    assert rows == []


def test_a_loop_and_the_depth_cap_are_named(db, gh_catalog, kitted):
    do_sync(db, gh_catalog, kitted)
    projects = live(db, gh_catalog)
    state = inventory.load(db, gh_catalog.id)
    ctx = kits._Ctx(db, state, service.rates_of(state))  # noqa: SLF001
    a, b = projects["kits/a"], projects["kits/b"]
    assert kits._unit(a, (), (a.id, b.id), ctx).issue == "cycle"  # noqa: SLF001
    deep = tuple(uuid.uuid4() for _ in range(kits.MAX_DEPTH + 1))
    assert kits._unit(a, (), deep, ctx).issue == "depth"  # noqa: SLF001


def test_a_renamed_component_stays_in_the_kit(client, db, gh_catalog, kitted):
    do_sync(db, gh_catalog, kitted)
    projects = live(db, gh_catalog)
    ysisi = projects["keychains/ysisi"]
    # FR-098: the binding is by id; the old path is only how it was found.
    db.add(
        ProjectPathHistory(
            project_id=ysisi.id, catalog_id=gh_catalog.id, path=ysisi.path
        )
    )
    ysisi.path = "keychains/ysisi-renamed"
    db.flush()
    components.bind_catalog(db, gh_catalog.id)
    kit = card_of(client, db, projects["kits/tags"])
    line = next(ln for ln in kit["components"] if ln["reference"] == "keychains/ysisi")
    assert (line["project_id"], line["path"]) == (
        str(ysisi.id),
        "keychains/ysisi-renamed",
    )
    # A fresh binding finds it through the path history too.
    assert components.resolve(db, gh_catalog.id, "keychains/ysisi") == ysisi.id


def test_a_kit_target_price_moves_the_discount_or_asks(client, db, gh_catalog, kitted):
    do_sync(db, gh_catalog, kitted)
    projects = live(db, gh_catalog)
    sliced(db, projects["keychains/ysisi"])
    kit = projects["kits/tags"]
    url = f"/api/v1/projects/{kit.id}/pricing"
    headers = auth(ana(db))
    g = card_of(client, db, kit)["groups"][0]
    price = D(g["price"])

    # Below the sum of its parts: a discount, the markups untouched.
    target = (price * D("0.9")).quantize(D("0.01"))
    r = client.put(url, headers=headers, json={"target_price": str(target)})
    assert r.status_code == 200, r.json()
    g = r.json()["groups"][0]
    assert D(g["price"]).quantize(D("0.01")) == target
    assert D(g["discount_percent"]) > 0
    assert r.json()["pricing"]["discount"] == "web"

    # Above it: the kit's own markup, after a confirmation.
    above = (price * D("1.2")).quantize(D("0.01"))
    r = client.put(url, headers=headers, json={"target_price": str(above)})
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "PRICE_ABOVE_PARTS_NEEDS_CONFIRM"
    assert D(err["details"]["markup_percent"]) > 50
    r = client.put(
        url, headers=headers, json={"target_price": str(above), "confirm": True}
    )
    assert r.status_code == 200, r.json()
    g = r.json()["groups"][0]
    assert D(g["price"]).quantize(D("0.01")) == above
    assert g["discount_percent"] is None


def test_a_server_kit_binds_when_saved(client, db, gh_catalog, kitted):
    do_sync(db, gh_catalog, kitted)
    headers = auth(ana(db))
    p = client.post(
        f"/api/v1/catalogs/{gh_catalog.id}/projects",
        headers=headers,
        json={"path": "kits/web-kit"},
    ).json()
    readme = client.get(f"/api/v1/projects/{p['id']}/readme", headers=headers).json()
    readme["other_yaml"] = "components:\n  - model: keychains/ysisi\n    qty: 2\n"
    saved = client.put(
        f"/api/v1/projects/{p['id']}/readme", headers=headers, json=readme
    ).json()
    project = db.get(Project, saved["id"])
    assert project is not None
    (line,) = card_of(client, db, project)["components"]
    assert (line["path"], line["quantity"]) == ("keychains/ysisi", 2)
