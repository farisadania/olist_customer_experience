import logging
import random
import unittest

import pandas as pd

from src.customer_experience_associations import (
    build_customer_experience_associations,
)
from src.html_report_renderer import (
    build_customer_experience_association_report,
)


logger = logging.getLogger(__name__)


class CustomerExperienceAssociationsTests(unittest.TestCase):
    def setUp(self):
        logger.info("Preparing low-review association test data.")
        row_count = 720
        rows = []
        base_date = pd.Timestamp("2018-01-01")
        random_generator = random.Random(42)
        for index in range(row_count):
            late = int(random_generator.random() < 0.3)
            seller_count = random_generator.choices(
                [1, 2, 3],
                weights=[0.6, 0.3, 0.1],
            )[0]
            installments = random_generator.choice([0, 1, 2, 3, 5])
            category = (
                "rare-category"
                if index >= 680
                else f"category-{random_generator.randrange(3)}"
            )
            low_review = int(
                random_generator.random()
                < 0.12 + late * 0.18 + (seller_count > 1) * 0.04
            )
            created_at = base_date + pd.Timedelta(days=index % 365)
            rows.append(
                {
                    "customer_id": f"customer-{index}",
                    "low_review_flag": low_review,
                    "late_delivery_flag": (
                        pd.NA if index % 47 == 0 else late
                    ),
                    "delivery_time_days": (
                        None if index % 53 == 0 else 2 + (index % 90) / 10
                    ),
                    "total_freight_value": (
                        None
                        if index % 59 == 0
                        else 2 + random_generator.randrange(100)
                    ),
                    "seller_count": (
                        None if index % 61 == 0 else seller_count
                    ),
                    "main_product_category": category,
                    "max_installments": (
                        None
                        if index % 67 == 0
                        else installments
                    ),
                    "total_item_value": 10 + random_generator.randrange(700),
                    "latest_review_creation_date": (
                        None if index % 71 == 0 else created_at
                    ),
                    "latest_review_answer_timestamp": (
                        created_at + pd.Timedelta(hours=index % 48)
                    ),
                }
            )
        self.metrics = pd.DataFrame(rows)
        self.datasets = {
            "customers": pd.DataFrame(
                {
                    "customer_id": [f"customer-{index}" for index in range(row_count)],
                    "customer_unique_id": [
                        f"unique-{index // 2}" for index in range(row_count)
                    ],
                }
            )
        }

    def test_builds_confidence_intervals_and_adjusted_odds_ratios(self):
        logger.info("Testing raw and adjusted low-review associations.")
        analysis = build_customer_experience_associations(
            self.datasets,
            self.metrics,
        )
        raw_rows = analysis["comparison_rows"]
        model_rows = analysis["model_rows"]

        self.assertEqual(len(analysis["factor_definitions"]), 8)
        self.assertGreater(
            analysis["overall_low_review_rate_percent"],
            0,
        )
        self.assertGreater(
            analysis["model_summary"]["excluded_orders"],
            0,
        )
        self.assertGreater(
            analysis["model_summary"]["customer_clusters"],
            0,
        )
        self.assertLess(
            analysis["model_summary"]["customer_clusters"],
            analysis["model_summary"]["model_orders"],
        )
        self.assertTrue(
            any(
                row["factor"] == "Late delivery"
                and row["group"] == "Late"
                and row["rate_ci_lower_percent"]
                <= row["low_review_rate_percent"]
                <= row["rate_ci_upper_percent"]
                for row in raw_rows
            )
        )
        self.assertTrue(
            any(
                row["factor"] == "Late delivery"
                and row["group"] == "Late"
                and row["adjusted_odds_ratio"] is not None
                and row["odds_ratio_ci_lower"]
                <= row["adjusted_odds_ratio"]
                <= row["odds_ratio_ci_upper"]
                and 0 <= row["q_value"] <= 1
                for row in model_rows
            )
        )
        self.assertFalse(
            any(
                row["factor"] == "Number of installments"
                and row["group"] == "0 installments"
                for row in raw_rows
            )
        )
        self.assertTrue(
            any(
                row["factor"] == "Product category"
                and row["group"] == "Other or missing (<100 eligible orders)"
                for row in model_rows
            )
        )

    def test_report_explains_associations_and_confidence_intervals(self):
        logger.info("Testing root-cause analysis report content.")
        analysis = build_customer_experience_associations(
            self.datasets,
            self.metrics,
        )
        report_html = build_customer_experience_association_report(
            analysis,
            "../data/processed/customer_experience_associations.csv",
        )

        self.assertIn("<h2>Investigating Potential Root Causes</h2>", report_html)
        self.assertIn("not proof of causes", report_html)
        self.assertIn("95% Wilson CI", report_html)
        self.assertIn("Adjusted odds ratios", report_html)
        self.assertIn("FDR q-value", report_html)
        self.assertIn("Visual overview: low-review rates by group", report_html)
        self.assertIn('id="association-factor-select"', report_html)
        self.assertIn('id="association-rate-chart"', report_html)
        self.assertIn("95% confidence interval", report_html)
        self.assertIn("Adjusted comparison", report_html)
        self.assertIn(
            "../data/processed/customer_experience_associations.csv",
            report_html,
        )

    def test_requires_low_review_outcome_and_factor_columns(self):
        logger.info("Testing validation for association-analysis input.")
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            build_customer_experience_associations(
                self.datasets,
                self.metrics.drop(columns=["seller_count"])
            )

        no_eligible_reviews = self.metrics.copy()
        no_eligible_reviews["low_review_flag"] = pd.NA
        with self.assertRaisesRegex(ValueError, "No delivered orders"):
            build_customer_experience_associations(
                self.datasets,
                no_eligible_reviews,
            )


if __name__ == "__main__":
    unittest.main()
