"""The membership gate (FR-016, FR-170).

Authorization in this product is one question: is the caller a member
of this catalog? An admin's platform role is deliberately absent here:
administering accounts grants no access to a catalog's content.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.catalogs.exceptions import CatalogNotFoundError, NotCatalogOwnerError
from app.catalogs.models import Catalog, CatalogMember, MemberRole
from app.users.models import User


def require_member(
    db: Session, catalog_id: uuid.UUID, user: User
) -> tuple[Catalog, MemberRole]:
    """Return the live catalog and the caller's role, or 404 as if absent."""
    row = db.execute(
        select(Catalog, CatalogMember.role)
        .join(CatalogMember, CatalogMember.catalog_id == Catalog.id)
        .where(
            Catalog.id == catalog_id,
            Catalog.active,
            CatalogMember.user_id == user.id,
            CatalogMember.active,
        )
    ).first()
    if row is None:
        raise CatalogNotFoundError(catalog_id)
    return row[0], row[1]


def require_owner(db: Session, catalog_id: uuid.UUID, user: User) -> Catalog:
    """Member management and deletion (FR-027). 403 for an editor."""
    catalog, role = require_member(db, catalog_id, user)
    if role is not MemberRole.OWNER:
        raise NotCatalogOwnerError
    return catalog
