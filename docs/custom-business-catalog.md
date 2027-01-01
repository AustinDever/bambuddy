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

### Filament Deals · US and USD

Open **Business → Filament Deals**. With authentication enabled this is an
administrator feature. Receiving also requires inventory update permission.
Enable authentication before exposing the instance. Favorites and targets
are shared by the shop.

- [x] Automatically refresh selected products from an authorized source.
      Manual prices and TSV imports remain optional. No FilaFetch dependency.
- [x] Filter by store, brand, material, color, net grams and refill.
      Compare pack, unit and kilogram costs with timestamps and product links.
- [x] Scheduled refresh, recorded lows, daily observations and 30/60/90-day averages.
- [x] Favorites, target notifications and optional low-stock limits.
- [x] Confirm received units and landed cost before creating internal spools.
- [x] Preview material savings for one print or a batch.
- [ ] Live verification with approved US retailer feeds. No credentials,
      retailer agreement or external catalog are bundled.

#### Store search

**Find filament online** keeps live results separate from saved offers. Without
a configured source, enter keywords and choose a domain to open a site-specific
Google search. Only clicking a link sends that query to Google. These links do
not import prices. Keep personal information out of search terms.

For in-app USD results configure an approved Shopify, Polymaker or WooCommerce
source as below. Use **Search** to query that store. This preview writes no
history or inventory. The operator can set `BAMBUDDY_FILAMENT_SEARCH` to a
single keyword phrase such as `black PETG` instead of setting
`BAMBUDDY_FILAMENT_PRODUCTS` to automatically refresh the matching offers.
Pass the variables to the application container and recreate it after changes.
Use only an authorized provider that permits the selected refresh and retention.

The [Shopify Storefront search API](https://shopify.dev/docs/api/storefront/latest/queries/search)
must accept tokenless US product searches. Results cover up to six products
and the first 20 variants each. WooCommerce checks the first 20 products and
skips variable parents. These are limited search results, not full stock lists.
Search ranking changes can mark offers missing. An empty scheduled result
retains the previous snapshot and reports a refresh failure. Interactive
searches have a 30-second cooldown. The API paths have offline regression
coverage only. No direct ELEGOO, SUNLU or Bambu Lab price access is bundled.

#### Automatic prices without maintaining a feed

Choose one adapter per instance. Set the environment variables below on the
server at deployment, never in a tracked file. Check the provider's permission
for automated lookup, local display and retained history first. Set
`BAMBUDDY_FILAMENT_APPROVED=yes` only after that check for these five adapters.
This switch records the operator's decision and grants no rights itself.
No adapter registers accounts, purchases subscriptions or places orders.
Unset `BAMBUDDY_FILAMENT_FEED` to stop outbound refreshes.

| BAMBUDDY_FILAMENT_FEED | One-time selection |
| --- | --- |
| `polymaker-us` | Built-in US shop. Defaults to `polymaker-petg-translucent`. Optionally set `BAMBUDDY_FILAMENT_PRODUCTS` to product handles from the shop. |
| `shopify-us` | Set `BAMBUDDY_FILAMENT_STORE` to an authorized HTTPS origin and `BAMBUDDY_FILAMENT_PRODUCTS` to product handles. |
| `woocommerce-us` | Same store variable. Supply numeric simple product or individual variation IDs supported by the [Woo Store API](https://developer.woocommerce.com/docs/apis/store-api/resources-endpoints/products/). |
| `jsonld-us` | Same store variable. Supply exact paths beginning with a slash. Requires a single [Product/Offer](https://schema.org/Offer) with USD, brand and explicit availability. |
| `keepa-us` | Supply uppercase US ASINs and an existing private `KEEPA_API_KEY` with sufficient credits. [Product queries](https://keepa.com/api-docs/product.html) consume one token per requested ASIN per check. Keepa is optional and may cost money. |

Supply one to six comma-separated selections. The origin must be a trusted
public HTTPS host without credentials or path. Store requests check robots
rules, do not follow redirects and never use URLs submitted through listing
forms. A failed selection rejects the entire snapshot. Pick products on one
store that can finish within 30 seconds. Refresh discovers variants on those
products, not the entire store. Completed snapshots mark absent offers missing.
Switching adapters also marks previous automatic offers missing on success.

Shopify matches [product JSON](https://shopify.dev/docs/api/ajax/reference/product)
against USD structured offers by variant ID, availability and price. The
Polymaker parser matched 11 variants of PETG Translucent in a local check of
store responses on 2026-12-31, including Clear at $18.99 for 1 kg. This tests
compatibility only. Review [Polymaker terms, section 10](https://shop.polymaker.com/policies/terms-of-service)
and obtain any required permission before enabling. No supplier authorization
is bundled. WooCommerce, generic JSON-LD and Keepa have offline tests only.
Keepa reports Amazon and New offers separately, never as direct manufacturer
prices. New offers can include Amazon. Unavailable series show last known
price. History accumulates locally from refreshes. No Keepa backfill, search
or credit purchase. Check your quota before enabling scheduled lookups.

Open **Business → Filament Deals**, check the source name and use **Refresh
feed**. Check the linked variant and shipping before relying on any estimate.
Use **Needs pack review** to confirm missing net grams and spool count once
for a uniform pack. Do not confirm mixed bundles. The override persists on
refresh. A contradictory pack causes the refresh to fail safely. Review daily
trends in each offer's history. Sort by USD/kg, USD/spool or change relative
to the displayed 30-day average. Never rely on automatic estimates as the
landed cost paid for physical inventory.

#### Getting started without a feed

Choose **Track a price manually**, paste a public HTTPS product link and
record the price for the entire pack. Use the same net filament weight for
each unit. Leave the weight or pack count blank if uncertain. Treat mixed
packs as unverified. Enter zero only for known free shipping. Use
**Update manual price or availability** on the same listing for later
observations. A different size or variant needs a separate listing.

Unit and kilogram estimates divide pack price plus known shipping by units
and total net weight respectively. Unknown shipping is excluded and labeled.
Taxes, coupons and conditional discounts are excluded unless already included
in the entered price. Compare like for like. Prices use integer USD cents
rounded half up for display. Targets compare the unrounded ratio. The savings
preview compares displayed USD/kg against a manually entered baseline and
never changes a saved estimate or a previous print.

History stores the last available USD/kg observation per UTC day for up to
90 observed days. Averages use only observed days inside each calendar window.
The recorded low includes earlier and intraday observations. Unavailable or
unverified offers do not contribute. Missing feed rows and observations older
than 48 hours are stale and cannot trigger new alerts. A timestamp records a
successful check, not when the merchant changed a price.

#### Price source permissions and setup

Source review on 2026-12-31 found no confirmed unrestricted price-tracking
feed for the three priority stores. Use manual observations until authorized.

| Store | Access checked | Integration status |
| --- | --- | --- |
| ELEGOO | [US affiliate program](https://us.elegoo.com/pages/elegoo-affiliate-impact-awin) | Confirm catalog access, retention and price-display rights separately. |
| SUNLU | [Terms](https://www.sunlu.com/policies/agreement) | Automated data use requires authorization. No storefront scraping. |
| Bambu Lab | [Affiliate link instructions](https://cdn1.bambulab.com/file/Create%20Affiliate%20Links.pdf) | Link creation does not grant a pricing API. No undocumented endpoints. |
| Adafruit | [Product API](https://www.adafruit.com/products_api) | Optional PLA category adapter. Obtain written approval for this app, display, history and refresh frequency before enabling it. |

Other stores including AliExpress, Overture, Flashforge,
Anycubic and Micro Center can be tracked manually or in an authorized
multi-store feed. No automatic checkout or marketplace scraping is implemented.

Set **one** runtime source on the application container and restart during
the planned manual deployment. Leave it unset for manual-only tracking.

1. Set `BAMBUDDY_FILAMENT_FEED` to a trusted credential-free HTTPS endpoint
   serving a complete UTF-8 tab-delimited snapshot. Only an operator sets
   this URL. No embedded credentials, query, fragment, redirects or compression.
   Limit the snapshot to 500 offers and 2 MB. A local network feed must have
   a trusted TLS certificate. Use only data authorized for comparison, history
   and alerts. This is a normalized format using [merchant TSV conventions](https://support.google.com/merchants/answer/14989239),
   with explicit pack metadata. It is not a generic storefront URL.
2. Alternatively, with Adafruit permission only, set `BAMBUDDY_FILAMENT_FEED=adafruit-pla`,
   `BAMBUDDY_ADAFRUIT_APPROVED=yes` and `BAMBUDDY_FEED_CONTACT` to the approved
   operator contact for the outbound User-Agent. This makes a single category
   785 request per refresh. Only explicitly recognized single-spool 1.75 mm PLA
   listings are imported. Shipping weight is never used for net weight. Data
   from Adafruit is attributed on each card. This adapter was tested against
   synthetic responses only. No approval or live access is claimed.

TSV example with synthetic data (literal tabs, one header and one row)

```tsv
id	store	link	brand	material	color	refill	price	availability	spools	grams_per_spool	pack_shipping
example-1	Example	https://example.invalid/item	Sample	PLA	Black	no	19.99 USD	in_stock	2	500	1.00 USD
```

Use globally unique persistent IDs across stores and variants. Supply a new
ID when changing pack identity. Use yes/no for refill, in_stock/out_of_stock
for availability, and current effective USD pack price. Blank spools,
grams_per_spool and pack_shipping are unknown. Invalid snapshots roll back
as a whole. The last good timestamp remains visible after a failed attempt.

Refresh runs every 12 hours by default. Change the interval to 1–168 hours
in the panel, within the provider agreement. The background monitor wakes
every five minutes. Manual requests respect the same interval. Failures
back off and honor Retry-After. Run one application scheduler per database.
If a source withdraws access, disable the source and remove affected cached
data in accordance with its terms.

#### Alerts and receiving

Enable **Messages from connected apps** on the desired notification providers.
Saving a target checks immediately. Further messages require the condition to
clear and become true again, or a new observation at a lower total at least
72 hours after the last trigger. Delivery is best effort, with a database claim
before sending to avoid duplicates. Check the notification log for failures.
An optional grams threshold sums remaining net weight of non-archived
internal spools matching brand, material and color case-insensitively.
No matching spools means zero. Refill and mounted stock of that color count
together. Spoolman mode disables stock conditions and receiving.

After physical receipt, enter individual units and the actual total including
tax, shipping and discounts. Confirm the review dialog. This writes standard
internal spools and an idempotency receipt in the same transaction. The
existing inventory field stores cost/kg based on actual cents and received
net grams. Check tare weights before weighing refills. If a response is lost,
inspect inventory and receipt notes before starting a new submission.

#### Backup and validation

Startup adds `custom_filament_deals`, `custom_filament_refresh` and
`custom_filament_receipts` through SQLAlchemy metadata. Preserve the full
SQLite database or PostgreSQL dump with spool and settings tables together.
Keep source configuration outside backups of the repository. After a restore
check listing IDs, history, favorites, receipt notes and spool counts before
reenabling feed updates. For rollback restore a pre-change backup and the
previous image together.

Smoke-test on a disposable database. With no feed, add the example offer,
check $10.50 each and $20.99/kg, filter by color, and preview a batch.
Save a $21/kg target twice and check for one alert. Raise the price, then
lower it to rearm. Cancel a receipt and check no inventory change. Confirm
two 500 g units for $25.79 and check both costs are $25.79/kg. With an
authorized test endpoint verify refresh, missing rows and malformed data
handling. No purchase, postage or printer dispatch is part of these tests.


## Phase 7 · Etsy and eBay order synchronization

Business marketplace synchronization is read-only and uses documented OAuth APIs. It stores an external order snapshot for review. It does not scrape storefront pages, create listings, buy postage, or silently create a Bambuddy sale. Refreshes are idempotent on provider and external order ID, so retrying sync updates an existing snapshot instead of duplicating it. Acknowledge marks a reviewed external order and is not a shipping command.

The API is under /api/v1/business/products/marketplaces:

- GET lists Etsy and eBay connection status without exposing tokens.
- POST /{provider}/authorize starts the PKCE/state-protected OAuth flow.
- GET /oauth/callback exchanges the short-lived code and encrypts access and refresh tokens with Bambuddy's existing MFA_ENCRYPTION_KEY or data-directory Fernet key. Tokens are never returned or logged.
- PUT /{provider} sets an Etsy shop ID after authorization.
- POST /{provider}/sync reads paid/unshipped Etsy receipts or eBay Fulfillment orders and upserts snapshots.
- GET /orders lists synchronized snapshots for manual mapping to catalog products and manual order creation.
- POST /orders/{id}/acknowledge records that a snapshot was reviewed.

Configuration is operator supplied at runtime and is never committed: BAMBUDDY_ETSY_CLIENT_ID, BAMBUDDY_ETSY_CLIENT_SECRET, BAMBUDDY_EBAY_CLIENT_ID, BAMBUDDY_EBAY_CLIENT_SECRET, and BAMBUDDY_MARKETPLACE_REDIRECT_URI (HTTPS). Set BAMBUDDY_EBAY_MODE=sandbox for test calls. Production eBay calls require production mode and approved scopes. Etsy requires an approved app and the transactions_r and shops_r scopes. Developer approval, shop IDs, redirect registration and OAuth consent are external prerequisites, so this repository does not claim a live marketplace connection. If approval or credentials are unavailable, use manual order entry and keep synchronization disabled. Shopify is deliberately not included in this phase.

Before enabling a provider, test its OAuth callback in a disposable account, confirm that the token key file or MFA_ENCRYPTION_KEY is backed up securely, and verify that external order data is not written to logs. Never paste credentials into GitHub or source-controlled compose files.


## Phase 8 · Business analytics

The read-only analytics endpoints are under /api/v1/business/products/analytics and require the same business administrator access as orders. GET /summary supports start and end dates, channel, SKU, and an include_cancelled flag. It returns integer USD cents for revenue, costs, profit, estimated versus realized freight, per-channel totals, and row-level missing-input flags. Discounts and refunds are subtracted from revenue when present in the historical snapshot. Actual shipment cost is used when recorded; otherwise the original freight estimate remains visible.

GET /export.csv accepts the same filters and exports only order metrics, never customer names, addresses, contact fields, or secrets. Missing cost fields are reported in the missing_inputs column rather than silently presenting an accounting-quality result. These are operational estimates, not tax or accounting advice. Cancelled orders are excluded by default and can be explicitly included for reconciliation.
