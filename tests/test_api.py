from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from backend import database, orders
from backend.api import app

CHOICE_URL = "/employees/1/choices/2026-12-07"
MONTH_URL = "/employees/1/months/2026-12"
# Mandagens frist er søndag kl. 14.00 dansk tid.
BEFORE_DEADLINE = datetime(2026, 12, 6, 13, 59, tzinfo=orders.COPENHAGEN)
AT_DEADLINE = BEFORE_DEADLINE.replace(hour=14, minute=0)


class TestLunchApi(TestCase):
    def setUp(self):
        directory = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.object(database, "DB_PATH", Path(directory) / "test.sqlite3"))
        self.enterContext(patch.object(database, "current_order_time", return_value=BEFORE_DEADLINE))
        self.clock = self.enterContext(
            patch.object(orders, "current_order_time", return_value=BEFORE_DEADLINE)
        )
        self.client = app.test_client()

    def test_health_returns_ok(self):
        response = self.client.get("/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "ok"})

    def test_saved_choice_appears_in_month(self):
        response = self.client.put(CHOICE_URL, json={"meal": "Pescetar"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"meal": "Pescetar"})
        self.assertIn(
            {"date": "2026-12-07", "meal": "Pescetar", "locked": False},
            self.month_rows(),
        )

    def test_deadline_rejects_changes_and_keeps_saved_choice(self):
        response = self.client.put(CHOICE_URL, json={"meal": "Pescetar"})
        self.assertEqual(response.status_code, 200)

        self.clock.return_value = AT_DEADLINE
        response = self.client.put(CHOICE_URL, json={"meal": "Vegetar"})

        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json(), {"error": "Bestillingsfristen er udløbet"})
        self.assertIn(
            {"date": "2026-12-07", "meal": "Pescetar", "locked": True},
            self.month_rows(),
        )

    def month_rows(self):
        response = self.client.get(MONTH_URL)
        self.assertEqual(response.status_code, 200)
        return response.get_json()
