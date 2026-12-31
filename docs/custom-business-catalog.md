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
Zero explicitly records no cost. These rates feed the calculator without changing selling prices.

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
- [x] Profitability calculator, per-product defaults and manual freight.
- [x] EasyPost quote-only integration and parcel templates.
- [ ] Protected customer records, manual orders and production workflow.
- [ ] Confirmed fulfillment, recovery and manual external labels.
- [x] Internal QR navigation and printable labels.
- [ ] Authorized Etsy and eBay imports with manual fallback.
- [ ] Analytics.
- [ ] End-to-end tests and verified deployment and recovery guide.

## Phase 2 · Profitability

Open **Business → Profitability** on a SKU. Estimate one unit per order.
Manually sum grams and machine minutes across the required quantities of all
components. Include purge and use the weighted average USD/kg for mixed
materials. Use average watts and USD/kWh. Machine wear includes maintenance
and depreciation. Blank shop overrides follow current settings, even after
saving. Zero overrides a shop amount. Enter applicable fees for the chosen
channel. Changing the channel label does not look up or replace fee rates.

Costs round to cents by line. The variable fee and reserve are rounded
together on pretax revenue, with any rounding difference assigned to the
reserve. Profit equals revenue minus all costs. Margin divides profit by
revenue. Profit per printer hour uses total printer time. Price floors round
up the base cost divided by the fraction remaining after fees, reserve and
desired margin (zero for break-even), then subtract buyer shipping, minimum
zero. These are conservative estimates before percentage rounding. Taxes,
live postage quotes and sales history are outside this calculator.

GET and PUT /api/v1/business/products/{id}/estimate use catalog permissions.
GET returns null until saved. PUT sends inputs and current revision (0 for
first save). Conflicts return 409. Only one scenario is saved per product.
Amounts use cents except electricity in thousandths of a dollar, percentages
in basis points. Trial price is temporary. No change to listings, files,
printer commands or stock. Back up the database before upgrading. Startup
adds custom_business_estimates on SQLite and PostgreSQL. An older image
leaves this table unused.

### LXC acceptance test

1. Set shop rates to $18 labor/hour, $0.50 wear/hour and $1 packaging.
2. Try a $22 item with 100 g at $20/kg, 120 minutes at 100 W and $0.15/kWh,
   10 labor minutes, $5 freight, $3 buyer shipping, 10% plus $0.45 fees,
   zero reserve and extras, and a 30% target.
3. Verify $14.98 total cost, $10.02 profit, 40.08% margin, $5.01 per hour,
   $10.87 break-even and $17.80 target. Save and reload. The trial price
   should revert to the catalog value. Check that stock is unchanged.
4. Override wear with zero and verify cost drops by $1. Try saving from
   a stale second tab and confirm the newer estimate is protected.

## Phase 3 · Parcel templates and rate comparison

Open **Business → Profitability → Parcel templates & shipping quotes**.
Templates store a unique name, outside dimensions in inches and total packed
weight in ounces (two decimals). Choose one to copy its values, then adjust
the packed weight if needed. Save a new name to reuse the adjustment. Delete
a template only after confirming. Deleting never changes a saved estimate.
Back up custom_business_parcels with the database before upgrades.

### Optional US rates

Enable Bambuddy sign-in and use an administrator account. Configure both
environment variables on the backend container using a private env file
outside the repository, readable only by its operator. Recreate the container
after changing them. Keep credentials out of the browser, logs and commits.

- EASYPOST_API_KEY holds the EasyPost test or production key.
- BAMBUDDY_SHIP_FROM holds one JSON object. For example,
  `{"street1":"1 Example St","city":"Cleveland","state":"OH","zip":"44101","residential":true}`.
  Substitute the actual origin. Use a two-letter uppercase state.

Use a test key first. Check that templates survive reload, then enter a US
destination and select **Get EasyPost rates**. Only this action sends the
origin, destination and packed parcel to EasyPost. No customer names, phone
numbers, email, product details or prices are needed. The app does not save
addresses or rate responses to the database. EasyPost processes the request
under its own policies. The backend uses only POST https://api.easypost.com/beta/rates
and does not create shipments or buy labels. This beta endpoint may change.

Verify test rates are marked and cannot be applied. Change the ZIP or weight
and check the results disappear. With a production key compare eligible USD
rates, cheapest first. Delivery days are estimates. **Use for freight** copies
the selected dollar amount only. Review it before saving product costs.
Changing the parcel clears the results but leaves any amount already copied
in the calculator. Requote before relying on it. Enter freight manually for
other providers, absent rates, service failures or unconfigured installations.
Verify that buyer shipping, inventory and catalog price remain unchanged.

The catalog API exposes GET/POST /shipping/templates, DELETE
/shipping/templates/{id} and POST /shipping/quotes under the products prefix.
API measurements are integer hundredths of inches/ounces. Rates use USD cents.

## Phase 4 · Customers and orders

Back up first. Startup adds custom_business_customers and custom_business_orders.
Enable authentication before storing contact and shipping information. The
catalog admin rules apply to /sales/customers and /sales/orders. Protect
backups as customer records. A previous image ignores these tables but still
sees stock movements. Cancel outstanding allocations before downgrading or
restore a consistent full backup.

Open Business → Customers & orders. Add a customer, then choose New order.
Select distinct SKUs and review unit costs. Saved estimates supply material,
power, wear, labor and extras when available. Include waste manually. Enter
packaging, fees and postage once per order. Profit is item sales plus buyer
shipping less unit costs times quantities and these order expenses. Customer
name, address and line details are frozen at creation. Cancel and recreate
incorrect orders. Edit contact details under Customers for future orders.

Test with two SKUs and limited stock. Allocate stock removes available units
from the finished ledger. Production shows remaining units to make. Record
new finished units in stock and allocate again. Confirm cancellation returns
only allocated units once. A ready order can be marked shipped and completed
without another deduction. No automatic print jobs or marketplace changes.

## Phase 6 · QR product, order and inventory labels

Each product, order and finished-inventory record can generate one stable QR label from Business. The QR contains only a random opaque token and a relative Bambuddy API path. It never embeds a SKU, customer name, address, order detail, credential or secret. The server stores the token mapping in custom_business_qr_codes and requires the normal administrator rule when authentication is enabled.

Use the QR button beside a product or order to open a printable SVG label. The inventory button uses the same product's stock ledger. Print preview should show only the selected label. Check it before printing and disable browser headers and footers. Printing is a local browser action and does not start a print job. Scan with a trusted internal Bambuddy session, or paste the token into Business → QR navigation. The resolver returns only the minimum internal record summary. Invalid, malformed, unknown or missing-target tokens fail safely. Keep backups of custom_business_qr_codes with the catalog database. Rotating a token is not automatic, so revoke access to an installation or restore a backup if a label is exposed.

## Phase 5 · Shipping and fulfillment

Back up before upgrading. Startup creates custom_business_labels for optional
manual PDFs. Order snapshots store recipient, parcel, offer, shipment and
tracking details. Protect the database, backups and label URLs as private.
Enable authentication before use. Do not downgrade while a purchase is
pending. Older builds do not enforce the shipment locks.

1. Allocate all stock. Open Shipping & labels on a ready order. For an
   existing Etsy, eBay, Pirate Ship or other label, enter carrier, tracking
   and actual postage. Optionally attach a trusted PDF up to 2 MiB. Download
   to print. Changes to tracking require a replacement if a PDF is on file.
2. Alternatively configure EasyPost as for Phase 3 and add BAMBUDDY_SHIP_NAME
   to the server environment. Sign in as administrator. Requesting rates
   sends the entered US recipient and parcel to EasyPost and saves an unpaid
   shipment. Check the saved address and dimensions before buying.
3. Leave BAMBUDDY_BUY_POSTAGE unset for normal testing. Test rates cannot be
   bought. Setting it to 1 permits real purchases with a production key.
   Confirm the exact amount within 15 minutes. This buys one label per order.
   Print from the returned link. No automatic purchase or retry occurs.
4. If the result is uncertain, reload and use Check EasyPost status. This
   only retrieves the original shipment. If no receipt is available, keep the
   order locked and reconcile the shipment ID with EasyPost support. Do not
   buy again. Refunds and voids are outside this version.
5. Actual postage replaces the estimate only in adjusted profit. The original
   estimate stays visible. Mark shipped at handoff and complete separately.
   Recording a label prevents cancellation. Orders without a label retain
   the existing manual shipping path. No marketplace or printer actions occur.

## Business roadmap

### Planned · Filament Deals

Optional, mobile-friendly US price comparison and restocking. Start with USD.

- [ ] Verify permitted feeds or APIs for ELEGOO, SUNLU and Bambu Lab. Evaluate
      Amazon, AliExpress, Polymaker, Overture, Flashforge, Anycubic and Micro
      Center as coverage expands. No FilaFetch account dependency.
- [ ] Filter by store, brand, material, color, weight and refill. Show pack
      total, cost per spool and kilogram, shipping when known, product link
      and last check. Flag stale prices and unverified pack sizes.
- [ ] Schedule configurable refreshes. Show price history, recorded lows
      and 30-, 60- and 90-day averages.
- [ ] Add favorites, price targets and deduplicated Bambuddy notifications
      with optional low-stock conditions.
- [ ] Confirm quantity and actual landed cost before adding spools to
      inventory. Never place orders automatically.
- [ ] Preview per-print and batch savings without rewriting historical costs.
