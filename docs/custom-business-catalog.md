# Custom business catalog: foundation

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
| GET | (none) | List active products (offset, limit, include_archived) |
| POST | (none) | Add a product |
| GET | /{id} | Retrieve a product, including archived products |
| PUT | /{id} | Replace editable fields; set active=false to archive |

No existing tables are modified. The new custom_business_products table is
created by Bambuddy's normal SQLAlchemy startup initialization. Take an
application/database backup before installing this version.

The next increment will expose these operations in the web interface, then add
business settings and profitability inputs. The API is an internal development
interface for now and does not yet provide order/inventory or shipping logic.
