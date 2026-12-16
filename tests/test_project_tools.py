import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "flow_components"))

from project_tools import retrieve_excerpts, sales_tool, trip_tool


class SalesToolTests(unittest.TestCase):
    def setUp(self):
        self.columns = ["ORDERDATE", "PRODUCTLINE", "SALES", "STATUS"]
        self.rows = [
            {"ORDERDATE": "2025-09-04", "PRODUCTLINE": "Classic Cars", "SALES": "1000", "STATUS": "Shipped"},
            {"ORDERDATE": "2025-09-23", "PRODUCTLINE": "Classic Cars", "SALES": "300", "STATUS": "Cancelled"},
            {"ORDERDATE": "2025-10-03", "PRODUCTLINE": "Classic Cars", "SALES": "700", "STATUS": "Shipped"},
            {"ORDERDATE": "2025-09-11", "PRODUCTLINE": "Planes", "SALES": "600", "STATUS": "Shipped"},
            {"ORDERDATE": "2025-10-16", "PRODUCTLINE": "Planes", "SALES": "800", "STATUS": "Shipped"},
        ]

    def test_comparison_excludes_cancelled_and_finds_largest_drop(self):
        result = sales_tool(
            "sales_product_comparison",
            "Which product line lost most shipped sales September to October 2025?",
            self.rows,
            self.columns,
        )
        self.assertIn("Classic Cars", result["summary"])
        self.assertIn("$300", result["summary"])
        cars = next(row for row in result["table"] if row["product_line"] == "Classic Cars")
        self.assertEqual(cars["previous_sales"], 1000)
        self.assertEqual(cars["current_sales"], 700)

    def test_missing_requested_month_is_not_silently_substituted(self):
        result = sales_tool(
            "sales_product_comparison",
            "Compare August and October 2025",
            self.rows,
            self.columns,
        )
        self.assertEqual(result["kind"], "error")
        self.assertIn("2025-08", result["summary"])

    def test_monthly_trend_uses_shipped_rows_only(self):
        result = sales_tool("sales_monthly_trend", "Show the monthly trend", self.rows, self.columns)
        self.assertEqual(result["chart"]["values"], [1600, 1500])

    def test_missing_columns_are_explained(self):
        result = sales_tool("sales_monthly_trend", "Show a trend", self.rows, ["ORDERDATE", "SALES"])
        self.assertEqual(result["kind"], "error")
        self.assertIn("PRODUCTLINE", result["summary"])


class TripToolTests(unittest.TestCase):
    def test_monday_closure_selects_another_indoor_stop(self):
        result = trip_tool(
            "Plan Monday, 4 January 2027 from 10:00 to 14:00 for PKR 2,000. "
            "Consider Lahore Museum and include one indoor stop."
        )
        self.assertEqual(result["kind"], "itinerary")
        self.assertTrue(any(stop["indoor"] for stop in result["stops"]))
        self.assertNotIn("Lahore Museum", [stop["name"] for stop in result["stops"]])
        self.assertLessEqual(result["estimated_total_pkr"], 2000)

    def test_too_small_budget_returns_reason_not_invalid_route(self):
        result = trip_tool("Plan Saturday from 10:00 to 14:00 for PKR 100.")
        self.assertEqual(result["kind"], "error")
        self.assertIn("budget", result["summary"])


class RetrievalTests(unittest.TestCase):
    def test_retrieval_returns_relevant_reference_excerpt(self):
        excerpts = retrieve_excerpts("Compare shipped sales by month and exclude cancelled orders", "sales")
        self.assertTrue(excerpts)
        self.assertIn("Sales", excerpts[0]["title"])
        self.assertIn("Shipped", excerpts[0]["excerpt"])


if __name__ == "__main__":
    unittest.main()
