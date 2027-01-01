"""Read-only, operator-selected US products. No outbound URLs from HTTP request bodies."""

import asyncio
import http.client
import json
import os
import re
from decimal import Decimal
from hashlib import sha256
from html.parser import HTMLParser
from urllib.parse import urlencode, urlsplit
from urllib.robotparser import RobotFileParser

import httpx

from backend.app.api.routes._oidc_helpers import assert_safe_public_https_url
from backend.app.services.filament_deals import Offer, Unavailable, cents

AGENT = "Bambuddy-Filament-Deals/1.0"
LIMIT = 4_000_000


def package(title, variant):
    """Use net weights, never a shipping weight. Leave ambiguous sizes out of rankings."""
    text = f"{title} {variant}".lower()
    masses = {
        Decimal(value) * (1000 if unit == "kg" else 1)
        for value, unit in re.findall(r"(?<![\d.])(\d{1,5}(?:\.\d{1,3})?)\s*(kg|g)\b", text)
    }
    counts = {int(n) for n in re.findall(r"\b(\d{1,3})\s*[- ]?(?:pack|rolls?|spools?|[x×]\s*(?=\d))", text)}
    counts.update(int(n) for n in re.findall(r"pack of (\d{1,3})\b", text))
    if len(masses) != 1 or len(counts) > 1 or re.search(r"mixed|assorted|bundle|combo|multi.pack|set of|\+", text):
        return None, None
    mass = masses.pop()
    count = counts.pop() if counts else 1
    if not count or mass <= 0:
        return None, None
    if count > 1:
        if "total" in text:
            mass /= count
        elif not re.search(r"\d\s*[×x]\s*\d|each|per (?:roll|spool)", text):
            return None, None
    if int(mass) != mass or mass > 50000:
        return None, None
    return count, int(mass)


def add(rows, *, store, link, title, variant, brand, price, available, color=None, code=None):
    assert_safe_public_https_url(link)
    if urlsplit(link).username is not None or urlsplit(link).fragment:
        raise ValueError("Unexpected product link")
    match = re.search(r"\b(PETG|PLA|ASA|ABS|TPU|PVA|PA6|PA12|PET|PC)(?:[- ]?(CF|GF))?(?=\b|\d)", title, re.IGNORECASE)
    if not match or re.search(r"\b(?:dryer|nozzle|holder|rack|empty|sample|extruder)\b", title, re.IGNORECASE):
        return
    material = "-".join(x.upper() for x in match.groups() if x)
    count, grams = package(title, variant)
    label = color or next(
        (
            v.strip()
            for v in reversed(variant.split("/"))
            if v.strip() and not re.search(r"\d\s*(?:kg|mm|g)\b|spool|refill|default title|pack", v, re.IGNORECASE)
        ),
        None,
    )
    if not label:
        label = "Unknown"
        count, grams = None, None
    key = "auto-" + sha256(f"{store}|{code or link}".encode()).hexdigest()
    if key in rows or len(rows) >= 500:
        raise ValueError("Duplicate or oversized selection")
    rows[key] = Offer(
        store=store,
        link=link,
        brand=brand,
        color=label,
        material=material,
        refill=bool(re.search(r"\b(?:refill|spoolless|without spool)\b", title + " " + variant, re.IGNORECASE)),
        count=count,
        grams=grams,
        price=price,
        available=available,
    )


class Products(HTMLParser):
    def __init__(self):
        super().__init__()
        self.active = False
        self.products = []

    def handle_starttag(self, tag, attrs):
        self.active = tag == "script" and dict(attrs).get("type") == "application/ld+json"

    def handle_endtag(self, tag):
        if tag == "script":
            self.active = False

    def handle_data(self, data):
        if self.active:
            self.collect(json.loads(data, parse_float=Decimal))

    def collect(self, value):
        if isinstance(value, list):
            for child in value:
                self.collect(child)
        elif isinstance(value, dict):
            if value.get("@type") == "Product":
                self.products.append(value)
            if "@graph" in value:
                self.collect(value["@graph"])


def product_page(rows, url, html, shop=None):
    parser = Products()
    parser.feed(html)
    parser.close()
    if len(parser.products) != 1:
        raise ValueError("Expected one structured product")
    product = parser.products[0]
    brand = product["brand"]
    if isinstance(brand, dict):
        brand = brand["name"]
    offers = product["offers"]
    offers = offers if isinstance(offers, list) else [offers]
    store = urlsplit(url).hostname
    variants = {str(v["id"]): v for v in shop["variants"]} if shop else {}
    if not offers or (not shop and len(offers) != 1):
        raise ValueError("Ambiguous offer")
    for offer in offers:
        price = cents(f"{offer['price']} {offer['priceCurrency']}")
        status = offer["availability"].rsplit("/", 1)[-1]
        if status not in {"InStock", "OutOfStock", "SoldOut", "PreOrder", "BackOrder"}:
            raise ValueError("Unsupported availability")
        available = status == "InStock"
        link = offer.get("url") or url
        if urlsplit(link).netloc != urlsplit(url).netloc:
            raise ValueError("Unexpected retailer")
        variant = ""
        if shop:
            code = link.removeprefix(url + "?variant=")
            item = variants.pop(code)
            if item["price"] != price or item["available"] is not available:
                raise ValueError("Storefront disagreement")
            variant = item["title"]
        elif link != url:
            raise ValueError("Select the exact product")
        add(
            rows,
            store=store,
            link=link,
            title=product["name"],
            variant=variant,
            brand=brand,
            price=price,
            available=available,
            color=None if shop else product.get("color"),
        )
    if variants:
        raise ValueError("Incomplete variants")


def woo(rows, base, product):
    prices = product["prices"]
    if prices["currency_code"] != "USD" or prices["currency_minor_unit"] != 2 or product.get("variations"):
        raise ValueError("Select one USD variant")
    if urlsplit(product["permalink"]).netloc != urlsplit(base).netloc or not prices["price"].isdigit():
        raise ValueError("Unexpected retailer or price")
    colors = [
        term["name"]
        for attr in product.get("attributes", [])
        if attr["name"].lower() == "color"
        for term in attr["terms"]
    ]
    add(
        rows,
        store=urlsplit(base).hostname,
        link=product["permalink"],
        title=product["name"],
        variant=product.get("variation", ""),
        brand=(product.get("brands") or [{"name": urlsplit(base).hostname}])[0]["name"],
        price=int(prices["price"]),
        available=product["is_in_stock"],
        color=colors[0] if len(colors) == 1 else None,
        code=str(product["id"]),
    )


def keepa(rows, products, codes):
    pending = set(codes)
    for p in products:
        code = p["asin"]
        pending.remove(code)
        if p["domainId"] != 1:
            raise ValueError("Expected US listings")
        for index, series in enumerate(("Amazon", "New offers")):
            values = p["csv"][index]
            if not values:
                continue
            if len(values) % 2:
                raise ValueError("Incomplete price series")
            latest = next((v for v in reversed(values[1::2]) if v > 0), None)
            if latest:
                add(
                    rows,
                    store="Keepa US · " + series,
                    link="https://www.amazon.com/dp/" + code,
                    title=p["title"],
                    variant="",
                    brand=p["brand"],
                    color=p.get("color"),
                    price=latest,
                    available=values[-1] > 0,
                )
    if pending:
        raise ValueError("Incomplete selection")


def keepa_request(codes):
    # Keep the key out of HTTP client's URL logs. Only one bounded, read-only request.
    params = urlencode({"key": os.environ["KEEPA_API_KEY"], "domain": 1, "asin": ",".join(codes), "days": 30})
    connection = http.client.HTTPSConnection("api.keepa.com", timeout=12)
    try:
        connection.request("GET", "/product?" + params, headers={"User-Agent": AGENT})
        response = connection.getresponse()
        if response.status != 200:
            raise Unavailable(response.getheader("Retry-After"))
        data = response.read(LIMIT + 1)
        if len(data) > LIMIT:
            raise ValueError("Oversize response")
        return json.loads(data)["products"]
    finally:
        connection.close()


async def read(client, url, robots=False, payload=None):
    async with client.stream("POST" if payload else "GET", url, **({"json": payload} if payload else {})) as response:
        if robots and response.status_code == 404:
            return ""
        if response.status_code != 200 or response.headers.get("content-encoding", "identity") != "identity":
            raise Unavailable(response.headers.get("retry-after"))
        data = bytearray()
        async for chunk in response.aiter_bytes(65536):
            data.extend(chunk)
            if len(data) > LIMIT:
                raise ValueError("Oversize response")
        return data.decode("utf-8-sig")


SEARCH = """
query Filament($term: String!) @inContext(country: US) {
  search(first: 6, query: $term, types: [PRODUCT]) {
    nodes { ... on Product {
      title handle vendor
      variants(first: 20) { nodes { id title availableForSale price { amount currencyCode } } }
    } }
  }
}
"""


def searchable():
    source = os.getenv("BAMBUDDY_FILAMENT_FEED")
    return (
        os.getenv("BAMBUDDY_FILAMENT_APPROVED") == "yes"
        and source in {"polymaker-us", "shopify-us", "woocommerce-us"}
        and (source == "polymaker-us" or bool(os.getenv("BAMBUDDY_FILAMENT_STORE")))
    )


def shop_results(base, result):
    if result.get("errors"):
        raise ValueError("Storefront search unavailable")
    rows = {}
    for product in result["data"]["search"]["nodes"]:
        handle = product["handle"]
        if not re.fullmatch("[a-z0-9-]+", handle):
            raise ValueError("Invalid handle")
        for variant in product["variants"]["nodes"]:
            code = variant["id"].removeprefix("gid://shopify/ProductVariant/")
            price = variant["price"]
            if not code.isdigit() or price["currencyCode"] != "USD":
                raise ValueError("Invalid US variant")
            amount = cents(f"{price['amount']} USD")
            if amount:
                add(
                    rows,
                    store=urlsplit(base).hostname,
                    link=f"{base}/products/{handle}?variant={code}",
                    title=product["title"],
                    variant=variant["title"],
                    brand=product["vendor"],
                    price=amount,
                    available=variant["availableForSale"],
                )
    return rows


async def discover(source, term=None):
    if os.getenv("BAMBUDDY_FILAMENT_APPROVED") != "yes":
        raise ValueError("Confirm provider access before enabling refresh")
    preset = source == "polymaker-us"
    selection = os.getenv("BAMBUDDY_FILAMENT_PRODUCTS", "polymaker-petg-translucent" if preset else "")
    codes = [part.strip() for part in selection.split(",")]
    if term is not None and (not searchable() or source != os.getenv("BAMBUDDY_FILAMENT_FEED")):
        raise ValueError("Select an approved searchable store")
    if term is None and (not all(codes) or len(codes) > 6 or len(set(codes)) != len(codes)):
        raise ValueError("Choose one to six distinct products")
    rows = {}
    if source == "keepa-us":
        if not all(re.fullmatch("[A-Z0-9]{10}", code) for code in codes):
            raise ValueError("Invalid ASIN")
        keepa(rows, await asyncio.to_thread(keepa_request, codes), codes)
    else:
        base = "https://shop.polymaker.com" if preset else os.environ["BAMBUDDY_FILAMENT_STORE"].rstrip("/")
        assert_safe_public_https_url(base)
        parts = urlsplit(base)
        if parts.username is not None or parts.path or parts.query or parts.fragment or parts.port:
            raise ValueError("Use an HTTPS store origin")
        headers = {"User-Agent": AGENT, "Accept-Encoding": "identity"}
        async with httpx.AsyncClient(headers=headers, timeout=10, follow_redirects=False, trust_env=False) as client:
            policy = await read(client, base + "/robots.txt", robots=True)
            if "<html" in policy.lower() or "<!doctype" in policy.lower():
                raise ValueError("Invalid robots response")
            rules = RobotFileParser()
            rules.parse(policy.splitlines())

            async def get(url, payload=None):
                if not rules.can_fetch(AGENT, url):
                    raise ValueError("Store disallows refresh")
                await asyncio.sleep(max(1, rules.crawl_delay(AGENT) or 0))
                return await read(client, url, payload=payload)

            if term is not None:
                if source == "woocommerce-us":
                    params = urlencode({"search": term, "per_page": 20})
                    products = json.loads(await get(base + "/wp-json/wc/store/v1/products?" + params))
                    if not isinstance(products, list):
                        raise ValueError("Unexpected products response")
                    for product in products:
                        if not product.get("variations") and product["prices"]["currency_code"] == "USD":
                            woo(rows, base, product)
                    return rows
                payload = {"query": SEARCH, "variables": {"term": term}}
                return shop_results(base, json.loads(await get(base + "/api/2026-10/graphql.json", payload)))

            for code in codes:
                before = len(rows)
                if source == "woocommerce-us" and code.isdigit():
                    product = json.loads(await get(base + "/wp-json/wc/store/v1/products/" + code))
                    if str(product["id"]) != code:
                        raise ValueError("Wrong product")
                    woo(rows, base, product)
                elif source == "jsonld-us" and re.fullmatch(r"/[\w/-]+", code):
                    product_page(rows, base + code, await get(base + code))
                elif source in {"polymaker-us", "shopify-us"} and re.fullmatch("[a-z0-9-]+", code):
                    url = base + "/products/" + code
                    shop = json.loads(await get(url + ".js"))
                    if shop["handle"] != code:
                        raise ValueError("Wrong handle")
                    product_page(rows, url, await get(url), shop)
                else:
                    raise ValueError("Invalid product selection")
                if len(rows) == before:
                    raise ValueError("No supported variants")
    if not rows:
        raise ValueError("No recognized filament")
    return rows
