"""Custom business product catalog, separate from Bambuddy's print inventory."""

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.core.auth import RequireAdminIfAuthEnabled
from backend.app.core.database import get_db
from backend.app.models.business_product import BusinessProduct
from backend.app.schemas.business_product import BusinessProductIn, BusinessProductResponse

router = APIRouter(
    prefix="/business/products",
    tags=["custom-business"],
    dependencies=[RequireAdminIfAuthEnabled()],
)


async def _get_product(db: AsyncSession, product_id: int) -> BusinessProduct:
    product = await db.get(BusinessProduct, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return product


async def _save(db: AsyncSession, product: BusinessProduct) -> BusinessProduct:
    try:
        await db.commit()
    except IntegrityError as exc:
        # The unique SKU constraint also protects against simultaneous saves.
        await db.rollback()
        raise HTTPException(status_code=409, detail="A product with this SKU already exists") from exc
    await db.refresh(product)
    return product


@router.get("", response_model=list[BusinessProductResponse])
async def list_products(
    db: AsyncSession = Depends(get_db, scope="function"),
    include_archived: bool = False,
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
    search: str = Query(default="", max_length=255),
):
    """List active products by SKU; archived products are opt-in."""
    query = select(BusinessProduct)
    if not include_archived:
        query = query.where(BusinessProduct.active.is_(True))
    needle = search.strip().lower()
    if needle:
        query = query.where(
            or_(
                func.lower(BusinessProduct.sku).contains(needle, autoescape=True),
                func.lower(BusinessProduct.name).contains(needle, autoescape=True),
                func.lower(BusinessProduct.description).contains(needle, autoescape=True),
            )
        )
    result = await db.execute(query.order_by(BusinessProduct.sku).offset(offset).limit(limit))
    return list(result.scalars().all())


@router.post("", response_model=BusinessProductResponse, status_code=201)
async def create_product(
    data: BusinessProductIn,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    product = BusinessProduct(**data.model_dump())
    db.add(product)
    return await _save(db, product)


@router.get("/{product_id}", response_model=BusinessProductResponse)
async def get_product(
    product_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    return await _get_product(db, product_id)


@router.put("/{product_id}", response_model=BusinessProductResponse)
async def replace_product(
    product_id: int,
    data: BusinessProductIn,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    """Replace editable fields. Archive with active=false; never delete records."""
    product = await _get_product(db, product_id)
    for field, value in data.model_dump().items():
        setattr(product, field, value)
    return await _save(db, product)
