import logging
import unittest

import pandas as pd

from src.data_quality_report import _render_order_level_report
from src.order_level_features import build_order_level_dataset


logger = logging.getLogger(__name__)


class OrderLevelFeatureTests(unittest.TestCase):
    def setUp(self):
        logger.info("Preparing order-level feature test data.")
        # Multiple item and payment rows expose join fan-out in the test fixture.
        self.datasets = {
            "orders": pd.DataFrame(
                {
                    "order_id": ["order-a", "order-b", "order-c"],
                    "customer_id": ["customer-a", "customer-b", "customer-c"],
                }
            ),
            "items": pd.DataFrame(
                {
                    "order_id": [
                        "order-a",
                        "order-a",
                        "order-a",
                        "order-b",
                        "order-b",
                    ],
                    "order_item_id": [1, 2, 3, 1, 2],
                    "product_id": [
                        "product-a",
                        "product-a",
                        "product-b",
                        "product-a",
                        "product-b",
                    ],
                    "seller_id": [
                        "seller-a",
                        "seller-a",
                        "seller-b",
                        "seller-a",
                        "seller-b",
                    ],
                    "price": [10.0, 15.0, 60.0, 10.0, 20.0],
                    "freight_value": [2.0, 3.0, 5.0, 1.0, 1.0],
                }
            ),
            "payments": pd.DataFrame(
                {
                    "order_id": ["order-a", "order-a", "order-a", "order-c", "order-c"],
                    "payment_type": [
                        "credit_card",
                        "credit_card",
                        "voucher",
                        "voucher",
                        "credit_card",
                    ],
                    "payment_installments": [2, 4, 1, 1, 1],
                    "payment_value": [20.0, 20.0, 60.0, 50.0, 50.0],
                }
            ),
            "reviews": pd.DataFrame(
                {
                    "order_id": ["order-a", "order-a", "order-b"],
                    "review_id": ["repeat-id", "latest-id", "repeat-id"],
                    "review_score": [1, 5, 4],
                    "review_comment_title": [None, "Latest", None],
                    "review_comment_message": [None, "Recent review", None],
                    "review_creation_date": [
                        "2018-01-01",
                        "2018-02-01",
                        "2018-01-03",
                    ],
                    "review_answer_timestamp": [
                        "2018-01-02",
                        "2018-02-02",
                        "2018-01-04",
                    ],
                }
            ),
            "customers": pd.DataFrame(
                {
                    "customer_id": ["customer-a", "customer-b", "customer-c"],
                    "customer_state": ["SP", "RJ", "MG"],
                }
            ),
            "products": pd.DataFrame(
                {
                    "product_id": ["product-a", "product-b"],
                    "product_category_name": ["category-a", "category-b"],
                }
            ),
            "category_translation": pd.DataFrame(
                {
                    "product_category_name": ["category-a", "category-b"],
                    "product_category_name_english": [
                        "Category A",
                        "Category B",
                    ],
                }
            ),
        }

    def test_aggregates_items_and_payments_before_joining(self):
        logger.info("Testing separate item and payment aggregation.")
        result = build_order_level_dataset(self.datasets).set_index("order_id")

        self.assertEqual(len(result), len(self.datasets["orders"]))
        self.assertTrue(result.index.is_unique)
        self.assertEqual(result.loc["order-a", "item_count"], 3)
        self.assertEqual(result.loc["order-a", "total_item_value"], 85.0)
        self.assertEqual(result.loc["order-a", "total_freight_value"], 10.0)
        self.assertEqual(result.loc["order-a", "seller_count"], 2)
        self.assertEqual(result.loc["order-a", "product_count"], 2)
        self.assertEqual(result.loc["order-a", "main_product_category"], "Category A")
        self.assertEqual(result.loc["order-a", "payment_value"], 100.0)
        self.assertEqual(result.loc["order-a", "max_installments"], 4)
        self.assertEqual(result.loc["order-a", "main_payment_type"], "voucher")

    def test_preserves_orders_and_selects_latest_review_per_order(self):
        logger.info("Testing order retention and latest-review selection.")
        result = build_order_level_dataset(self.datasets).set_index("order_id")

        self.assertEqual(len(result), 3)
        self.assertEqual(result.loc["order-a", "latest_review_score"], 5)
        self.assertEqual(result.loc["order-b", "latest_review_score"], 4)
        self.assertEqual(result.loc["order-b", "latest_review_id"], "repeat-id")
        self.assertEqual(result.loc["order-b", "main_product_category"], "Category B")
        self.assertEqual(result.loc["order-c", "item_count"], 0)
        self.assertEqual(result.loc["order-c", "total_item_value"], 0)
        self.assertEqual(result.loc["order-c", "payment_value"], 100.0)
        self.assertEqual(result.loc["order-c", "main_payment_type"], "credit_card")
        self.assertTrue(pd.isna(result.loc["order-c", "latest_review_score"]))
        self.assertEqual(result.loc["order-c", "customer_state"], "MG")
        self.assertEqual(result.loc["order-b", "payment_value"], 0)

    def test_logs_and_reraises_processing_errors(self):
        logger.info("Testing processing error logging and propagation.")
        with self.assertLogs("src.order_level_features", level="ERROR") as logs:
            with self.assertRaises(ValueError):
                build_order_level_dataset({})

        self.assertTrue(
            any("_require_columns failed" in message for message in logs.output)
        )
        self.assertTrue(
            any("build_order_level_dataset failed" in message for message in logs.output)
        )

    def test_order_level_report_displays_only_the_first_five_rows(self):
        logger.info("Testing the order-level report example rows.")
        dataset = pd.DataFrame(
            {
                "order_id": [f"sample-{index}" for index in range(1, 7)],
                "customer_state": ["SP"] * 6,
                "item_count": [1, 2, 3, 4, 5, 6],
                "total_item_value": [10, 20, 30, 40, 50, 60],
                "total_freight_value": [1, 2, 3, 4, 5, 6],
                "payment_value": [11, 22, 33, 44, 55, 66],
                "latest_review_id": [f"review-{index}" for index in range(1, 7)],
            }
        )

        report_html = _render_order_level_report(
            dataset,
            ["order_id", "customer_state"],
            "order_level_features.csv",
        )

        self.assertIn("<h3>Example rows (first 5)</h3>", report_html)
        for index in range(1, 6):
            self.assertIn(f"<td>sample-{index}</td>", report_html)
        self.assertNotIn("sample-6", report_html)


if __name__ == "__main__":
    unittest.main()
