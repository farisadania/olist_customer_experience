import logging
import unittest

import pandas as pd

from src.customer_experience_analysis import build_customer_experience_analysis
from src.html_report_renderer import build_customer_experience_analysis_report


logger = logging.getLogger(__name__)


class CustomerExperienceAnalysisTests(unittest.TestCase):
    def setUp(self):
        logger.info("Preparing grouped customer-experience analysis data.")
        self.datasets = {
            "customers": pd.DataFrame(
                {
                    "customer_id": ["customer-1", "customer-2", "customer-3", "customer-4"],
                    "customer_unique_id": [
                        "repeat-customer",
                        "repeat-customer",
                        "single-customer",
                        "repeat-customer",
                    ],
                }
            ),
            "items": pd.DataFrame(
                {
                    "order_id": [
                        "order-1",
                        "order-1",
                        "order-1",
                        "order-2",
                        "order-3",
                        "order-4",
                    ],
                    "seller_id": [
                        "seller-1",
                        "seller-1",
                        "seller-2",
                        "seller-1",
                        "seller-1",
                        "seller-2",
                    ],
                }
            ),
        }
        self.metrics = pd.DataFrame(
            {
                "order_id": ["order-1", "order-2", "order-3", "order-4"],
                "customer_id": [
                    "customer-1",
                    "customer-2",
                    "customer-3",
                    "customer-4",
                ],
                "order_status": ["delivered", "delivered", "canceled", "delivered"],
                "main_product_category": ["books", "books", "toys", "toys"],
                "customer_state": ["SP", "SP", "RJ", "RJ"],
                "main_payment_type": ["credit_card", "credit_card", "boleto", "boleto"],
                "max_installments": [1, 1, 2, 5],
                "total_item_value": [100.0, 20.0, 30.0, 50.0],
                "total_freight_value": [10.0, 5.0, 0.0, 5.0],
                "latest_review_score": [1, 4, None, 2],
                "low_review_flag": [1, 0, pd.NA, 1],
                "on_time_delivery_flag": [0, 1, pd.NA, 0],
                "late_delivery_flag": [1, 0, pd.NA, 1],
                "cancellation_flag": [0, 0, 1, 0],
                "delivery_delay_days": [1.5, -1.0, None, 2.0],
                "delivery_time_days": [3.0, 2.0, None, 5.0],
                "freight_share_of_order_value": [
                    10 / 110,
                    5 / 25,
                    0.0,
                    5 / 55,
                ],
            }
        )

    def test_builds_dimension_metrics_with_eligible_counts(self):
        logger.info("Testing grouped metric values and eligible populations.")
        analysis = build_customer_experience_analysis(self.datasets, self.metrics)
        grouped_rows = {
            (row["dimension"], row["group"]): row
            for row in analysis["summary_rows"]
        }
        self.assertEqual(
            {dimension["dimension"] for dimension in analysis["dimension_definitions"]},
            {
                "Product category",
                "Seller",
                "Customer state",
                "Delivery status",
                "Freight-cost range",
                "Payment type",
                "Order-value range",
                "Maximum installments",
            },
        )

        books = grouped_rows[("Product category", "books")]
        self.assertEqual(books["order_count"], 2)
        self.assertEqual(books["reviewed_delivered_orders"], 2)
        self.assertEqual(books["low_review_count"], 1)
        self.assertEqual(books["low_review_rate_percent"], 50.0)
        self.assertEqual(books["delivery_comparison_orders"], 2)
        self.assertEqual(books["cancelled_orders"], 0)
        self.assertEqual(books["repeat_customers"], 1)
        self.assertEqual(books["customers"], 1)
        self.assertEqual(books["repeat_customer_rate_percent"], 100.0)

        toys = grouped_rows[("Product category", "toys")]
        self.assertEqual(toys["reviewed_delivered_orders"], 1)
        self.assertEqual(toys["cancellation_rate_percent"], 50.0)

    def test_seller_groups_deduplicate_order_seller_pairs_but_overlap(self):
        logger.info("Testing disclosed overlap for orders with multiple sellers.")
        analysis = build_customer_experience_analysis(self.datasets, self.metrics)
        seller_rows = {
            row["group"]: row
            for row in analysis["summary_rows"]
            if row["dimension"] == "Seller"
        }

        self.assertEqual(seller_rows["seller-1"]["order_count"], 3)
        self.assertEqual(seller_rows["seller-2"]["order_count"], 2)
        self.assertIn(
            "Seller groups therefore overlap",
            next(
                item["definition"]
                for item in analysis["dimension_definitions"]
                if item["dimension"] == "Seller"
            ),
        )

    def test_report_renders_interactive_comparisons_and_download_link(self):
        logger.info("Testing interactive grouped analysis report content.")
        analysis = build_customer_experience_analysis(self.datasets, self.metrics)
        report_html = build_customer_experience_analysis_report(
            analysis,
            "../data/processed/customer_experience_analysis.csv",
        )

        self.assertIn("<h2>Descriptive Comparisons</h2>", report_html)
        self.assertIn('id="analysis-dimension-select"', report_html)
        self.assertIn('id="analysis-metric-select"', report_html)
        self.assertIn('id="analysis-minimum-select"', report_html)
        self.assertIn('"Highest " + metricKind + "s ("', report_html)
        self.assertIn("Overall benchmark", report_html)
        self.assertIn('id="customer-experience-analysis-data"', report_html)
        self.assertIn("populationText(row, metric)", report_html)
        self.assertIn("Seller groups therefore overlap", report_html)
        self.assertIn("Freight-cost range", report_html)
        self.assertNotIn("<th>Low-review rate</th>", report_html)
        self.assertIn(
            "../data/processed/customer_experience_analysis.csv",
            report_html,
        )
        self.assertIn("Download full CSV", report_html)

    def test_report_omits_download_link_when_not_provided(self):
        logger.info("Testing optional grouped-analysis download link.")
        analysis = build_customer_experience_analysis(self.datasets, self.metrics)
        report_html = build_customer_experience_analysis_report(analysis, None)

        self.assertNotIn("Download full CSV", report_html)


if __name__ == "__main__":
    unittest.main()
