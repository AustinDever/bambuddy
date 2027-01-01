"""Custom business product catalog, separate from Bambuddy's print inventory."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from backend.app.api.routes.business_shipments import router as shipments_router
from backend.app.api.routes.business_orders import router as sales_router
from backend.app.api.routes.filament_deals import router as deals_router
from backend.app.api.routes.business_marketplaces import router as marketplaces_router
from backend.app.api.routes.business_analytics import router as analytics_router
from backend.app.api.routes.library import _ensure_library_file_visible, get_library_file_plates
from backend.app.core.auth import RequireAdminIfAuthEnabled, require_ownership_permission
from backend.app.core.database import get_db
from backend.app.core.permissions import Permission
from backend.app.models.business_product import (
    BusinessCostDefaults,
    BusinessProduct,
    BusinessProductFile,
    ParcelTemplate,
    ProductEstimate,
    StockMovement,
)
from backend.app.models.library import LibraryFile
from backend.app.schemas.business_product import (
    BusinessProductIn,
    BusinessProductResponse,
    CostDefaults,
    EstimateRecord,
    MovementResponse,
    ProductFileIn,
    ProductFileResponse,
    StockAdjustment,
    StockResponse,
)
from backend.app.services import business_shipping as shipping

_admin = RequireAdminIfAuthEnabled()
router = APIRouter(
    prefix="/business/products",
    tags=["custom-business"],
    dependencies=[_admin],
)
# Static /deals must precede /{product_id}.
router.include_router(deals_router)
router.include_router(marketplaces_router)
router.include_router(analytics_router)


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


@router.get("/defaults", response_model=CostDefaults)
async def get_cost_defaults(db: AsyncSession = Depends(get_db, scope="function")):
    row = await db.get(BusinessCostDefaults, 1)
    if row is None:
        return CostDefaults(labor_hour_cents=None, wear_hour_cents=None, packaging_order_cents=None)
    return row


@router.put("/defaults", response_model=CostDefaults)
async def replace_cost_defaults(
    data: CostDefaults,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    row = await db.get(BusinessCostDefaults, 1)
    if row is None:
        db.add(BusinessCostDefaults(id=1, **data.model_dump()))
    else:
        for field, value in data.model_dump().items():
            setattr(row, field, value)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Reload defaults before saving again") from exc
    return data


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


_library_read = require_ownership_permission(Permission.LIBRARY_READ_ALL, Permission.LIBRARY_READ_OWN)


def _file_response(link: BusinessProductFile, file: LibraryFile) -> ProductFileResponse:
    return ProductFileResponse(
        id=link.id,
        filename=file.filename,
        file_id=file.id,
        plate_index=None if link.plate_index == -1 else link.plate_index,
        quantity=link.quantity,
    )


@router.get("/{product_id}/files", response_model=list[ProductFileResponse])
async def list_product_files(
    product_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    auth_result=Depends(_library_read),
):
    await _get_product(db, product_id)
    user, can_read_all = auth_result
    query = (
        LibraryFile.active()
        .join(BusinessProductFile, BusinessProductFile.file_id == LibraryFile.id)
        .add_columns(BusinessProductFile)
        .where(BusinessProductFile.product_id == product_id)
        .order_by(BusinessProductFile.id)
    )
    if not can_read_all:
        if user is None:
            return []
        query = query.where(LibraryFile.created_by_id == user.id)
    return [_file_response(link, file) for file, link in (await db.execute(query)).all()]


@router.post("/{product_id}/files", response_model=ProductFileResponse, status_code=201)
async def add_product_file(
    product_id: int,
    data: ProductFileIn,
    db: AsyncSession = Depends(get_db, scope="function"),
    auth_result=Depends(_library_read),
):
    await _get_product(db, product_id)
    file = _ensure_library_file_visible(await db.get(LibraryFile, data.file_id), *auth_result)
    if data.plate_index is not None:
        info = await get_library_file_plates(file.id, db, auth_result)
        if not any(plate["index"] == data.plate_index for plate in info["plates"]):
            raise HTTPException(status_code=422, detail="Plate not found in library file")
    link = BusinessProductFile(
        product_id=product_id,
        file_id=file.id,
        plate_index=-1 if data.plate_index is None else data.plate_index,
        quantity=data.quantity,
    )
    db.add(link)
    try:
        await db.flush()
        response = _file_response(link, file)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="File link conflict. Reload and try again.") from exc
    return response


@router.delete("/{product_id}/files/{link_id}", status_code=204)
async def remove_product_file(
    product_id: int,
    link_id: int,
    db: AsyncSession = Depends(get_db, scope="function"),
    auth_result=Depends(_library_read),
):
    link = await db.get(BusinessProductFile, link_id)
    if link is None or link.product_id != product_id:
        raise HTTPException(status_code=404, detail="Link not found")
    _ensure_library_file_visible(await db.get(LibraryFile, link.file_id), *auth_result)
    await db.delete(link)
    await db.commit()


@router.get("/{product_id}/choices")
async def file_choices(
    product_id: int,
    search: str = Query(default="", max_length=255),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db, scope="function"),
    auth_result=Depends(_library_read),
):
    """Compact, cross-folder selection with the same access rules as linked files."""
    await _get_product(db, product_id)
    user, can_read_all = auth_result
    query = LibraryFile.active()
    if not can_read_all:
        if user is None:
            return []
        query = query.where(LibraryFile.created_by_id == user.id)
    query = query.where(func.lower(LibraryFile.filename).contains(search.strip().lower(), autoescape=True))
    rows = await db.scalars(query.order_by(LibraryFile.filename, LibraryFile.id).offset(offset).limit(51))
    return [{"id": row.id, "filename": row.filename} for row in rows]


def _history(product_id: int):
    return (
        select(StockMovement)
        .where(StockMovement.product_id == product_id)
        .order_by(StockMovement.revision.desc())
    )


@router.get("/{product_id}/stock", response_model=StockResponse)
async def get_stock(
    product_id: int,
    before: int | None = Query(default=None, gt=0, le=2147483647),
    db: AsyncSession = Depends(get_db, scope="function"),
):
    await _get_product(db, product_id)
    query = _history(product_id)
    latest = await db.scalar(query.limit(1))
    if before is not None:
        query = query.where(StockMovement.revision < before)
    if latest is not None:
        query = query.where(StockMovement.revision <= latest.revision)
    return {
        "balance": latest.balance if latest else 0,
        "revision": latest.revision if latest else 0,
        "movements": (await db.scalars(query.limit(20))).all() if latest else [],
    }


@router.post("/{product_id}/stock", response_model=MovementResponse, status_code=201)
async def adjust_stock(
    product_id: int,
    data: StockAdjustment,
    db: AsyncSession = Depends(get_db, scope="function"),
    actor=_admin,
):
    product = await _get_product(db, product_id)
    if not product.active:
        raise HTTPException(status_code=409, detail="Reactivate this product before adjusting stock")
    latest = await db.scalar(_history(product_id).limit(1))
    conflict = "Stock changed. Refresh the balance and check history before retrying."
    if data.expected_revision != (latest.revision if latest else 0):
        raise HTTPException(status_code=409, detail=conflict)
    balance = (latest.balance if latest else 0) + data.delta
    if not 0 <= balance <= 2147483647:
        raise HTTPException(status_code=422, detail="Resulting stock must be between 0 and 2147483647")
    movement = StockMovement(
        product_id=product_id,
        revision=data.expected_revision + 1,
        delta=data.delta,
        balance=balance,
        reason=data.reason,
        actor_id=actor.id if actor else None,
    )
    db.add(movement)
    try:
        await db.flush()
        response = MovementResponse.model_validate(movement)
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=conflict) from exc
    return response


@router.get("/{product_id}/estimate", response_model=EstimateRecord | None)
async def get_estimate(product_id: int, db: AsyncSession = Depends(get_db, scope="function")):
    await _get_product(db, product_id)
    row = await db.get(ProductEstimate, product_id)
    if row is None:
        return None
    return {"revision": row.revision, "inputs": json.loads(row.inputs_json)}


@router.put("/{product_id}/estimate", response_model=EstimateRecord)
async def save_estimate(
    product_id: int,
    data: EstimateRecord,
    db: AsyncSession = Depends(get_db, scope="function"),
):
    product = await _get_product(db, product_id)
    if not product.active:
        raise HTTPException(status_code=409, detail="Archived products are read-only")
    if data.inputs.fee_bps + data.inputs.reserve_bps + data.inputs.margin_bps >= 10000:
        raise HTTPException(status_code=422, detail="Fees, reserve and margin must total less than 100%")
    revision = data.revision + 1
    payload = data.inputs.model_dump_json()
    conflict = "Estimate changed. Reload before saving."
    if data.revision == 0:
        db.add(ProductEstimate(product_id=product_id, revision=revision, inputs_json=payload))
    else:
        result = await db.execute(
            update(ProductEstimate)
            .where(ProductEstimate.product_id == product_id, ProductEstimate.revision == data.revision)
            .values(revision=revision, inputs_json=payload)
        )
        if result.rowcount != 1:
            raise HTTPException(status_code=409, detail=conflict)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail=conflict) from exc
    return {"revision": revision, "inputs": data.inputs}


@router.get("/shipping/templates")
async def shipping_settings(admin=_admin, db: AsyncSession = Depends(get_db, scope="function")):
    rows = await db.scalars(select(ParcelTemplate).order_by(ParcelTemplate.name))
    return {
        "configured": admin is not None and shipping.origin() is not None,
        "templates": [shipping.TemplateOut.model_validate(row) for row in rows],
    }


@router.post("/shipping/templates", response_model=shipping.TemplateOut, status_code=201)
async def create_template(data: shipping.TemplateIn, db: AsyncSession = Depends(get_db, scope="function")):
    row = ParcelTemplate(**data.model_dump())
    db.add(row)
    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise HTTPException(status_code=409, detail="Parcel name already exists") from exc
    await db.refresh(row)
    return row


@router.delete("/shipping/templates/{template_id}", status_code=204)
async def delete_template(template_id: int, db: AsyncSession = Depends(get_db, scope="function")):
    row = await db.get(ParcelTemplate, template_id)
    if row is None:
        raise HTTPException(status_code=404, detail="Parcel not found")
    await db.delete(row)
    await db.commit()


@router.post("/shipping/quotes", response_model=list[shipping.Rate])
async def shipping_quotes(data: shipping.QuoteRequest, admin=_admin):
    if admin is None:
        raise HTTPException(status_code=403, detail="Enable authentication for external quotes")
    sender = shipping.origin()
    if sender is None:
        raise HTTPException(status_code=503, detail="Shipping is not configured")
    try:
        return await shipping.quote(data, sender)
    except shipping.QuoteUnavailable as exc:
        raise HTTPException(status_code=502, detail="Shipping rates unavailable") from exc


router.include_router(sales_router)
router.include_router(shipments_router)
