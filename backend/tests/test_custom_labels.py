import os
from unittest import IsolatedAsyncioTestCase
from unittest.mock import AsyncMock, patch

from backend.app.services import business_labels as labels

ADDRESS = {"street1": "1 Example St", "city": "Cleveland", "state": "OH", "zip": "44101"}
RATE = {"carrier": "USPS", "service": "Ground", "rate": "6.01", "currency": "USD",
        "id": "rate_test", "mode": "production"}
SHIPMENT = {"mode": "production", "id": "shp_test", "rates": [RATE]}
RECEIPT = {
    **SHIPMENT, "selected_rate": RATE, "tracking_code": "123", "status": "in_transit",
    "postage_label": {"label_url": "https://easypost-files.s3.us-west-2.amazonaws.com/example.pdf"},
}


class LabelTests(IsolatedAsyncioTestCase):
    async def test_quote_purchase_refresh(self):
        import json

        with patch.dict(os.environ, EASYPOST_API_KEY="mock", BAMBUDDY_BUY_POSTAGE="1",
                        BAMBUDDY_SHIP_FROM=json.dumps(ADDRESS), BAMBUDDY_SHIP_NAME="Shop"), patch.object(
            labels, "call", AsyncMock(side_effect=[SHIPMENT, RECEIPT, RECEIPT])
        ) as call:
            offer = await labels.prepare(labels.Destination(**ADDRESS, name="Test"),
                                         labels.Parcel(length=600, width=500, height=200, weight=500))
            pending = {"sid": offer["sid"], "rate": offer["rates"][0]}
            shipment = await labels.buy(pending)
            self.assertEqual(shipment["actual"], 601)
            self.assertEqual(call.await_args.args, ("/shp_test/buy", {"rate": {"id": RATE["id"]}}))
            self.assertEqual((await labels.refresh(shipment))["status"], "in_transit")
            self.assertEqual(call.await_args.args, ("/shp_test",))

    async def test_buy_protections(self):
        pending = {"sid": "shp_test", "rate": RATE}
        with patch.dict(os.environ, BAMBUDDY_BUY_POSTAGE="0"), patch.object(labels, "call", AsyncMock()) as call:
            with self.assertRaises(labels.Unavailable):
                await labels.buy(pending)
            os.environ["BAMBUDDY_BUY_POSTAGE"] = "1"
            with self.assertRaises(labels.Unavailable):
                await labels.buy({**pending, "rate": {**RATE, "mode": "test"}})
            call.assert_not_awaited()
        for bad in [{"id": "shp_other"}, {"mode": "test"}, {"selected_rate": None},
                    {"postage_label": {"label_url": "https://example.org/fake.pdf"}}]:
            with self.assertRaises(labels.Unavailable):
                labels.receipt({**RECEIPT, **bad}, pending)
