# Custom business catalog and finished inventory

The custom catalog is deliberately separate from Bambuddy projects, library
files, spool inventory and print queue. It represents products that the
business sells, not individual print jobs or finished inventory quantities.

## Product record

- Stable numeric ID for future order items and QR codes.
- Unique ASCII SKU (case normalized to uppercase).
- Name, optional description and active/archived status.
- Optional selling price in integer USD cents. This first implementation is
  USD-only; unset and zero are distinct.
- Created and updated timestamps.

Products are archived rather than deleted so future orders can preserve their
references. No customer data, secrets, marketplace calls, label purchases or
printer commands are part of this increment.

## API

All routes below use /api/v1/business/products. They require an administrator
when Bambuddy authentication is enabled, following the core authorization
convention. Keep authentication enabled on any installation with business data.

| Method | Path suffix | Purpose |
| --- | --- | --- |
| GET | (none) | List active products (search, offset, limit, include_archived) |
| POST | (none) | Add a product |
| GET | /{id} | Retrieve a product, including archived products |
| PUT | /{id} | Replace editable fields; set active=false to archive |

No existing tables are modified. The new custom_business_products table is
created by Bambuddy's normal SQLAlchemy startup initialization. Take an
application/database backup before installing this version.

## Web interface

Open **Business** in the sidebar. Administrators can search by SKU, name or
description, create and edit products, set a USD selling price, and archive
or reactivate products. A blank price is not set. Include archived products
using the checkbox. Results are paginated on the server, 25 at a time.
The fork-specific interface initially uses English; upstream translations are
unchanged. The API does not yet provide order or shipping logic.

## Business settings

Open **Business → Business settings** to save shop-wide labor per hour,
machine wear per print hour and packaging per order. Blank clears an estimate.
Zero explicitly records no cost. These estimates do not change selling prices
or calculate profit yet.

GET and PUT /api/v1/business/products/defaults share catalog access controls.
PUT replaces all three fields (labor_hour_cents, wear_hour_cents,
packaging_order_cents). Each accepts null or an integer from 0 to 2147483647
in USD cents. A new installation returns null for all three until first save.
Startup creates custom_business_cost_defaults, a single-row table on SQLite
and PostgreSQL. Include it in full database backups. Rolling back the image
leaves this additive table unused. Verify saved amounts after restoring.

## Product file links

Administrators with library read access can GET or POST
`/api/v1/business/products/{id}/files`. Send a library file ID and the
positive integer quantity required per product, for example
`{"file_id":42,"quantity":2,"plate_index":1}`. Omit plate_index for a
whole file. Use the actual index from the library plate list. The server
checks plate existence when linking. Recheck links after replacing a file.

DELETE `/api/v1/business/products/{id}/files/{link_id}` removes only the
association. To change quantity, remove and re-add the link. Trashed files
stay hidden until restored. Include custom_business_product_files in backups.
Linking never queues prints or adjusts stock.

## Phase 1 · Files & stock

Expand **Files & stock** on a product. Search across accessible folders by
filename and choose the whole file or a 3MF plate. The selector uses
GET /{id}/choices with search and offset (50 rows plus one lookahead).
Check that the component quantity represents one sellable unit.

Finished stock starts at zero. Use positive units for receipts and negative
units for removals. Record a reason for every change. To correct a mistake,
enter a compensating movement. Archived products retain read-only history.
Stock is independent of spool inventory, file links, and printer activity.

- GET /{id}/stock returns balance, revision and the latest 20 movements.
  Pass before=<revision> to browse older entries without changing the current balance.
- POST /{id}/stock accepts e.g. `{"expected_revision":0,"delta":5,"reason":"Opening count"}`.
  Each entry stores the resulting balance, revision, timestamp, reason and
  administrator ID (null with authentication off). A unique product/revision
  pair prevents double counting. After a conflict or uncertain save, refresh
  and review history before submitting again. Negative balances are rejected.

Startup creates custom_business_stock_movements without altering existing
tables. Include this ledger in full backups with the catalog and library.
Rolling the image back leaves the additional table intact. After restore,
verify the latest count and history for a known SKU, including archived ones.

### Manual verification

On a test installation link one whole file and one plate with quantity two.
Reload and unlink the plate. Verify the original file remains and no print
was queued. Add five units, remove two, and confirm three remain after reload.
Try removing four and verify the balance stays at three. Archive and restore
the product and verify both movements remain.

## Custom development checklist

- [x] Catalog API (#3) and catalog interface (#4).
- [x] Shop-wide cost settings (#5).
- [x] API for linking accessible library files and plates with quantities.
- [x] Product file and plate selector in the catalog interface.
- [x] Finished stock adjustments and movement history.
- [ ] Profitability calculator, per-product defaults and manual freight.
- [ ] EasyPost quote-only integration and parcel templates.
- [ ] Protected customer records, manual orders and production workflow.
- [ ] Confirmed fulfillment, recovery and manual external labels.
- [ ] Internal QR navigation and printable labels.
- [ ] Authorized Etsy and eBay imports with manual fallback.
- [ ] Analytics.
- [ ] End-to-end tests and verified deployment and recovery guide.
