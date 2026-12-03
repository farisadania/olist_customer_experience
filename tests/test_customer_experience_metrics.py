import logging
import unittest

import pandas as pd

from src.customer_experience_metrics import (
    build_customer_experience_metrics,
    render_customer_experience_metrics_report,
)


logger = logging.getLogger(__name__)


class CustomerExperienceMetricsTests(unittest.TestCase):
    def setUp(self):
        '''Creates synthetic orders with measurable and incomplete outcomes.'''
        logger.info("Preparing customer-experience metric test data.")
        self.datasets = {
            "customers": pd.DataFrame(
                {
                    "customer_id": [
                        "customer-1",
                        "customer-2",
                        "customer-3",
                        "customer-4",
                        "customer-5",
                        "customer-6",
                    ],
                    "customer_unique_id": [
                        "repeat-customer",
                        "single-customer-2",
                        "single-customer-3",
                        "repeat-customer",
                        "single-customer-5",
                        None,
                    ],
                }
            )
        }
        self.order_level_dataset = pd.DataFrame(
            {
                "order_id": [
                    "order-1",
                    "order-2",
                    "order-3",
                    "order-4",
                    "order-5",
                    "order-6",
                ],
                "customer_id": [
                    "customer-1",
                    "customer-2",
                    "customer-3",
                    "customer-4",
                    "customer-5",
                    "customer-6",
                ],
                "order_status": [
                    "delivered",
                    "delivered",
                    "canceled",
                    "delivered",
                    "delivered",
                    "delivered",
                ],
                "latest_review_score": [1, 4, 2, 3, 5, None],
                "order_purchase_timestamp": [
                    "2018-01-01",
                    "2018-01-01",
                    "2018-01-01",
                    "2018-01-01",
                    "2018-01-01",
                    "2018-01-01",
                ],
                "order_delivered_customer_date": [
                    "2018-01-03",
                    "2018-01-02",
                    None,
                    "2018-01-04",
                    None,
                    "2018-01-03",
                ],
                "order_estimated_delivery_date": [
                    "2018-01-02",
                    "2018-01-04",
                    "2018-01-03",
                    "2018-01-02",
                    "2018-01-02",
                    "2018-01-03",
                ],
                "total_item_value": [100, 20, 30, 30, 50, 90],
                "total_freight_value": [10, 5, 0, 0, 5, 10],
            }
        )

    def test_builds_metrics_with_metric_specific_denominators(self):
        '''Calculates all requested measures and keeps ineligible rows unscored.'''
        logger.info("Testing customer-experience metric formulas and populations.")
        metrics, summary = build_customer_experience_metrics(
            self.datasets,
            self.order_level_dataset,
        )
        results = {row["metric"]: row for row in summary}
        metrics = metrics.set_index("order_id")

        self.assertAlmostEqual(results["Low-review rate"]["value"], 25.0)
        self.assertEqual(results["Low-review rate"]["numerator"], 1)
        self.assertEqual(results["Low-review rate"]["denominator"], 4)
        self.assertAlmostEqual(results["Average review score"]["value"], 3.25)
        self.assertAlmostEqual(results["On-time delivery rate"]["value"], 50.0)
        self.assertAlmostEqual(results["Late-delivery rate"]["value"], 50.0)
        self.assertAlmostEqual(results["Cancellation rate"]["value"], 100 / 6)
        self.assertAlmostEqual(results["Average delivery delay"]["value"], 1.5)
        self.assertAlmostEqual(
            results["Delivery time from purchase to arrival"]["value"],
            2.0,
        )
        self.assertAlmostEqual(
            results["Freight value share of order value"]["value"],
            (10 / 110 + 5 / 25 + 0 + 0 + 5 / 55 + 10 / 100) / 6 * 100,
        )
        self.assertAlmostEqual(results["Repeat-order rate"]["value"], 25.0)
        self.assertEqual(metrics.loc["order-1", "low_review_flag"], 1)
        self.assertEqual(metrics.loc["order-2", "on_time_delivery_flag"], 1)
        self.assertEqual(metrics.loc["order-1", "late_delivery_flag"], 1)
        self.assertEqual(metrics.loc["order-3", "cancellation_flag"], 1)
        self.assertEqual(metrics.loc["order-1", "repeat_customer_flag"], 1)
        self.assertEqual(metrics.loc["order-4", "repeat_customer_flag"], 1)
        self.assertTrue(pd.isna(metrics.loc["order-3", "low_review_flag"]))
        self.assertTrue(pd.isna(metrics.loc["order-5", "delivery_time_days"]))
        self.assertTrue(pd.isna(metrics.loc["order-6", "repeat_customer_flag"]))

    def test_logs_and_reraises_invalid_order_grain(self):
        '''Rejects duplicate orders and preserves logged processing errors.'''
        logger.info("Testing customer-experience metric validation errors.")
        duplicate_orders = pd.concat(
            [self.order_level_dataset, self.order_level_dataset.iloc[[0]]],
            ignore_index=True,
        )
        with self.assertLogs("src.customer_experience_metrics", level="ERROR") as logs:
            with self.assertRaisesRegex(ValueError, "order_id must be unique"):
                build_customer_experience_metrics(self.datasets, duplicate_orders)

        self.assertTrue(
            any(
                "build_customer_experience_metrics failed" in message
                for message in logs.output
            )
        )

    def test_metrics_report_displays_results_and_definitions(self):
        '''Renders the metric summaries and CSV link for the HTML report tab.'''
        logger.info("Testing customer-experience metric report rendering.")
        _, summary = build_customer_experience_metrics(
            self.datasets,
            self.order_level_dataset,
        )
        report_html = render_customer_experience_metrics_report(
            summary,
            "../data/processed/customer_experience_metrics.csv",
        )

        self.assertIn("<h2>Customer Experience Metrics</h2>", report_html)
        self.assertIn("Low-review rate", report_html)
        self.assertIn("25.00%", report_html)
        self.assertIn("Delivered-order timeliness", report_html)
        self.assertIn("Delivered-order review outcomes", report_html)
        self.assertIn(
            'aria-labelledby="delivery-timeliness-title delivery-timeliness-description"',
            report_html,
        )
        self.assertIn("On time: 2", report_html)
        self.assertIn("Late: 2", report_html)
        self.assertIn("Low review (1-2): 1", report_html)
        self.assertIn("Review score 3-5: 3", report_html)
        self.assertEqual(report_html.count('class="metric-bar-card"'), 6)
        self.assertIn("<h4>Average review score</h4>", report_html)
        self.assertIn("<h4>Cancellation rate</h4>", report_html)
        self.assertIn("<h4>Average delivery delay</h4>", report_html)
        self.assertIn(
            "<h4>Delivery time from purchase to arrival</h4>",
            report_html,
        )
        self.assertIn("<h4>Freight value share of order value</h4>", report_html)
        self.assertIn("<h4>Repeat-order rate</h4>", report_html)
        self.assertIn("Scale: 0-5 points", report_html)
        self.assertIn("Scale: 0-100%", report_html)
        self.assertIn("Scale: 0-2.00 days", report_html)
        self.assertIn("customer_unique_id level", report_html)
        self.assertIn(
            "../data/processed/customer_experience_metrics.csv",
            report_html,
        )


if __name__ == "__main__":
    unittest.main()
