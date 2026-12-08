import logging
import unittest
from pathlib import Path

import pandas as pd

from src.data_quality import (
    _add_issue,
    build_data_quality_check,
)
from src.html_report_renderer import render_project_report_html
from src.data_relationships import establish_dataset_relationships


logger = logging.getLogger(__name__)


class DataQualityReportTests(unittest.TestCase):
    def setUp(self):
        logger.info("Preparing source tables for data quality checks.")
        self.datasets = {
            "orders": pd.DataFrame(
                [
                    {
                        "order_id": "order-a",
                        "customer_id": "customer-a",
                        "order_status": "delivered",
                        "order_purchase_timestamp": "2018-01-01",
                        "order_approved_at": "2018-01-02",
                        "order_delivered_carrier_date": "2018-01-03",
                        "order_delivered_customer_date": "2018-01-04",
                        "order_estimated_delivery_date": "2018-01-05",
                    },
                    {
                        "order_id": "order-b",
                        "customer_id": "customer-b",
                        "order_status": "canceled",
                        "order_purchase_timestamp": "2018-01-01",
                        "order_approved_at": None,
                        "order_delivered_carrier_date": None,
                        "order_delivered_customer_date": None,
                        "order_estimated_delivery_date": "2018-01-08",
                    },
                    {
                        "order_id": "order-c",
                        "customer_id": "customer-c",
                        "order_status": "delivered",
                        "order_purchase_timestamp": "2018-01-01",
                        "order_approved_at": "2018-01-02",
                        "order_delivered_carrier_date": "2018-04-30",
                        "order_delivered_customer_date": "2018-05-01",
                        "order_estimated_delivery_date": "2018-01-10",
                    },
                    {
                        "order_id": "order-d",
                        "customer_id": "customer-d",
                        "order_status": "delivered",
                        "order_purchase_timestamp": "2018-01-10",
                        "order_approved_at": "2018-01-11",
                        "order_delivered_carrier_date": "2018-01-04",
                        "order_delivered_customer_date": "2018-01-05",
                        "order_estimated_delivery_date": "2018-01-15",
                    },
                    {
                        "order_id": "order-e",
                        "customer_id": "customer-e",
                        "order_status": "on-the-way",
                        "order_purchase_timestamp": "2018-01-01",
                        "order_approved_at": "2018-01-02",
                        "order_delivered_carrier_date": "2018-01-03",
                        "order_delivered_customer_date": "2018-01-04",
                        "order_estimated_delivery_date": "2018-01-05",
                    },
                    {
                        "order_id": "order-a",
                        "customer_id": "customer-a",
                        "order_status": "delivered",
                        "order_purchase_timestamp": "2018-01-01",
                        "order_approved_at": "2018-01-02",
                        "order_delivered_carrier_date": "2018-01-03",
                        "order_delivered_customer_date": "2018-01-04",
                        "order_estimated_delivery_date": "2018-01-05",
                    },
                ]
            ),
            "items": pd.DataFrame(
                {
                    "order_id": ["order-a", "order-a", "order-c", "order-d"],
                    "order_item_id": [1, 2, 1, 1],
                    "product_id": ["product-a", "product-b", "product-a", "product-b"],
                    "seller_id": ["seller-a", "seller-a", "seller-b", "seller-b"],
                    "price": [10.0, -2.0, 20.0, 15.0],
                    "freight_value": [2.0, 1.0, 3.0, 2.0],
                }
            ),
            "payments": pd.DataFrame(
                {
                    "order_id": ["order-a", "order-c", "order-d"],
                    "payment_sequential": [1, 1, 1],
                    "payment_value": [12.0, 23.0, 17.0],
                }
            ),
            "reviews": pd.DataFrame(
                [
                    {
                        "review_id": "review-a",
                        "order_id": "order-a",
                        "review_score": 2,
                        "review_comment_title": None,
                        "review_comment_message": None,
                        "review_creation_date": "2018-01-05",
                        "review_answer_timestamp": "2018-01-06",
                    },
                    {
                        "review_id": "review-c",
                        "order_id": "order-c",
                        "review_score": None,
                        "review_comment_title": None,
                        "review_comment_message": None,
                        "review_creation_date": None,
                        "review_answer_timestamp": None,
                    },
                    {
                        "review_id": "review-d",
                        "order_id": "order-d",
                        "review_score": 4,
                        "review_comment_title": "First",
                        "review_comment_message": None,
                        "review_creation_date": "2018-01-06",
                        "review_answer_timestamp": "2018-01-07",
                    },
                    {
                        "review_id": "review-d",
                        "order_id": "order-d",
                        "review_score": 4,
                        "review_comment_title": "Second",
                        "review_comment_message": None,
                        "review_creation_date": "2018-01-06",
                        "review_answer_timestamp": "2018-01-07",
                    },
                ]
            ),
            "customers": pd.DataFrame(
                {
                    "customer_id": [
                        "customer-a",
                        "customer-b",
                        "customer-c",
                        "customer-d",
                        "customer-e",
                    ],
                    "customer_unique_id": ["unique-a", "unique-b", "unique-c", "unique-d", "unique-e"],
                    "customer_state": ["SP", "RJ", "MG", "SP", "BA"],
                }
            ),
            "products": pd.DataFrame(
                {
                    "product_id": ["product-a", "product-b"],
                    "product_category_name": ["category-a", "category-b"],
                }
            ),
            "sellers": pd.DataFrame({"seller_id": ["seller-a", "seller-b"]}),
            "category_translation": pd.DataFrame(
                {
                    "product_category_name": ["category-a", "category-b"],
                    "product_category_name_english": ["Category A", "Category B"],
                }
            ),
        }
        self.dataset_filenames = {
            name: f"{name}.csv" for name in self.datasets
        }

    def test_sample_group_size_is_stored_without_example_key(self):
        logger.info("Testing sample group sizes for findings without example keys.")
        issues = []
        _add_issue(
            issues,
            "warning",
            "orders",
            "missing_timestamp_values",
            12,
            sample_rows=[{"order_id": "order-a"}],
            sample_group_size=12,
        )

        self.assertEqual(issues[0]["sample_group_size"], 12)

    def test_quality_checks_and_metric_readiness(self):
        logger.info("Testing data quality checks and metric readiness.")
        report = build_data_quality_check(
            self.datasets,
            Path("."),
            self.dataset_filenames,
        )
        findings = {
            (issue["table"], issue["check"]): issue
            for issue in report["issues"]
        }

        self.assertIn(("orders", "duplicate_primary_key"), findings)
        self.assertIn(("orders", "missing_timestamp_values"), findings)
        self.assertIn(("orders", "unexpected_order_status"), findings)
        self.assertIn(
            ("orders", "delivered_orders_without_valid_review_score"),
            findings,
        )
        self.assertIn(("reviews", "missing_review_scores"), findings)
        self.assertIn(("reviews", "duplicate_review_records"), findings)
        self.assertIn(("items", "numeric_value_out_of_range"), findings)
        self.assertIn(("orders", "delivery_duration_out_of_range"), findings)
        self.assertEqual(
            report["datasets"]["orders"]["order_status_counts"]["canceled"],
            1,
        )

        readiness = {
            item["metric"]: item for item in report["metric_readiness"]
        }
        self.assertEqual(readiness["Low-review rate"]["eligible_records"], 3)
        self.assertEqual(readiness["Low-review rate"]["complete_records"], 2)
        self.assertEqual(readiness["Cancellation rate"]["eligible_records"], 5)
        self.assertEqual(
            readiness["Delivery time from purchase to arrival"]["complete_records"],
            3,
        )
        self.assertEqual(readiness["Repeat-order rate"]["complete_records"], 5)
        self.assertTrue(
            any(
                decision["area"] == "Source records"
                for decision in report["cleaning_decisions"]
            )
        )

    def test_html_report_documents_readiness_and_cleaning_decisions(self):
        logger.info("Testing data quality report documentation.")
        report = build_data_quality_check(
            self.datasets,
            Path("."),
            self.dataset_filenames,
        )
        order_level_dataset = pd.DataFrame(
            {
                "order_id": ["order-a"],
                "total_item_value": [8.0],
                "total_freight_value": [3.0],
                "payment_value": [12.0],
                "latest_review_id": ["review-a"],
            }
        )

        relationship_analysis = establish_dataset_relationships(self.datasets)
        report_html = render_project_report_html(
            report,
            self.datasets,
            relationship_analysis,
            order_level_dataset,
            "../data/processed/order_level_features.csv",
        )

        self.assertIn("Metric readiness", report_html)
        self.assertIn("Recommended data handling", report_html)
        self.assertIn(
            "This is the shared starting point for customer-experience metrics and prediction.",
            report_html,
        )
        self.assertIn(
            "Item and payment records are aggregated separately before joining to avoid multiplying values.",
            report_html,
        )
        self.assertIn(
            "<th>Recommendation</th><th>Reason</th>",
            report_html,
        )
        self.assertIn(
            "Preserve source rows and columns during profiling.",
            report_html,
        )
        self.assertIn(
            "Dropping or imputing data before understanding it could hide quality issues.",
            report_html,
        )
        self.assertIn("Order status counts", report_html)
        self.assertIn("Low-review rate", report_html)
        self.assertIn("canceled", report_html)


if __name__ == "__main__":
    unittest.main()
