import json

from django.test import TestCase, Client


class LenderComparisonTests(TestCase):
    def setUp(self):
        self.client = Client(HTTP_HOST="127.0.0.1")
        self.client.get("/")
        csrf = self.client.cookies.get("csrftoken")
        headers = {"HTTP_X_CSRFTOKEN": csrf.value if csrf else ""}
        demo = self.client.post(
            "/api/v1/auth/demo/",
            "{}",
            content_type="application/json",
            **headers,
        )
        self.assertEqual(demo.status_code, 200)
        self.access = demo.json()["access"]
        self.headers = {
            "HTTP_AUTHORIZATION": "Bearer " + self.access,
            "HTTP_X_CSRFTOKEN": csrf.value if csrf else "",
        }

    def test_lender_catalog_is_seeded_for_new_demo_workspace(self):
        lenders = self.client.get("/api/v1/lenders/", **self.headers)
        types = self.client.get("/api/v1/auto-loans/types/", **self.headers)
        self.assertEqual(lenders.status_code, 200)
        self.assertGreaterEqual(lenders.json()["count"], 34)
        self.assertEqual(types.status_code, 200)
        self.assertEqual(types.json()["count"], 15)

    def test_used_car_offer_search_and_calculators(self):
        search = self.client.post(
            "/api/v1/auto-loans/offers/search/",
            json.dumps({
                "category": "used_car",
                "vehicle_cost": 800000,
                "loan_amount": 680000,
                "tenure_months": 60,
                "monthly_income": 50000,
                "sort_by": "lowest_interest",
            }),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(search.status_code, 200)
        self.assertGreaterEqual(search.json()["count"], 1)
        first = search.json()["results"][0]
        self.assertIn("lender", first)
        self.assertIn("emi", first)
        self.assertGreater(decimal(first["down_payment"]), 0)

        emi = self.client.post(
            "/api/v1/auto-loans/emi/calculate/",
            json.dumps({"principal": 680000, "annual_rate": 9.75, "tenure_months": 60}),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(emi.status_code, 200)
        self.assertGreater(decimal(emi.json()["emi"]), 0)

        down = self.client.post(
            "/api/v1/auto-loans/down-payment/calculate/",
            json.dumps({"vehicle_cost": 800000, "ltv": 85, "loan_amount": 680000}),
            content_type="application/json",
            **self.headers,
        )
        self.assertEqual(down.status_code, 200)
        self.assertEqual(decimal(down.json()["down_payment"]), decimal("120000"))


def decimal(value):
    from decimal import Decimal
    return Decimal(str(value))
