# Olist Customer Experience: Predicting Dissatisfaction and Improving Seller Performance

This project uses the Olist Brazilian E-Commerce dataset to understand customer experience and, ultimately, identify delivered orders that may receive low customer ratings. The intended target is a review score of 1 or 2. The primary audience is marketplace operations, seller quality, and customer support teams; the intended decision is which orders or seller categories may need proactive monitoring or support.

The current pipeline downloads and profiles the source data, checks data quality, builds a one-row-per-order analytical dataset, investigates low-review associations, and generates reports. The roadmap below describes the full analysis and modeling goals; model training and evaluation remain planned.

Report in progress: https://farisadania.github.io/olist_customer_experience/olist_customer_experience_report.html

## How the current pipeline is organized

The pipeline runs these stages in order:

1. **Download the source data** — `run_customer_experience_pipeline.py` retrieves the Olist dataset through KaggleHub.
2. **Load the source tables** — the pipeline reads the required CSV files and the geolocation ZIP-prefix lookup.
3. **Establish dataset relationships** — `data_relationships.py` describes and measures how the source tables connect.
4. **Build data-quality checks** — `data_quality.py` profiles columns and returns structured findings, date checks, and metric-readiness counts.
5. **Create the order-level dataset** — `order_level_dataset.py` aggregates items, payments, reviews, and customer details to one row per order.
6. **Calculate customer-experience metrics** — `customer_experience_metrics.py` adds per-order metric fields and summarizes the results.
7. **Compare customer-experience groups** — `customer_experience_analysis.py` compares the metrics across categories, sellers, states, delivery statuses, freight and order-value ranges, payment types, and installment counts.
8. **Investigate potential root causes** — `customer_experience_associations.py` compares low-review rates and fits an adjusted logistic regression.
9. **Build report outputs** — `report_file_writer.py` writes the report files, while `html_report_renderer.py` generates the HTML content.

`html_report_renderer.py` has separate builders for dataset relationships, data quality, the order-level dataset, and customer-experience reporting, then combines them into the four-tab HTML report. The customer-experience tab contains overall metrics, grouped descriptive comparisons, and a separate potential-root-causes investigation. `report_file_writer.py` writes that HTML and the related JSON, text, and CSV outputs. Modeling work is not implemented yet; when added, it should have distinct steps for preparing a leakage-safe modeling table, splitting by time, preprocessing, training, and evaluation.

## Project goals and roadmap

### 1. Define the business problem

- **Goal:** Identify delivered orders that may receive low customer ratings.
- **Target:** Review score of 1 or 2.
- **Audience:** Marketplace operations, seller quality, and customer support teams.
- **Decision:** Which orders or seller categories may need proactive monitoring or support?

### 2. Set up the project

- Create a GitHub repository.
- Create folders for raw data, processed data, notebooks, reports, and dashboards.
- Download the Olist e-commerce dataset.
- Record the dataset version and download date.
- Document business assumptions and project limitations.

### 3. Review the data structure

Use the orders, order items, customers, sellers, products, reviews, payments, and category translation files.

Understand the main relationships:

- A customer places an order.
- An order may contain several items.
- An item is associated with a product and seller.
- An order may have several payment records.
- A delivered order may have one or more review records.

### 4. Check data quality

- Identify missing timestamps and review scores.
- Check duplicate order IDs and review records.
- Inspect unusual or cancelled order statuses.
- Check for negative prices or implausible delivery durations.
- Determine whether the data is complete enough for each proposed metric.
- Document every cleaning decision.

### 5. Establish one row per order

Aggregate order items and payments before joining them to the order table.

For each order, calculate:

- Number of items.
- Total item value.
- Total freight value.
- Number of sellers.
- Number of products.
- Main product category.
- Payment value.
- Maximum installment count.
- Main payment type.
- Customer state.

If there are duplicate reviews, choose and document a transparent rule, such as selecting the latest review.

### 6. Create customer-experience metrics

Calculate:

- Low-review rate.
- Average review score.
- On-time delivery rate.
- Late-delivery rate.
- Cancellation rate.
- Average delivery delay.
- Delivery time from purchase to arrival.
- Freight value as a share of order value.
- Repeat-order rate at the customer level.

Use `customer_unique_id` rather than `customer_id` when identifying repeat customers.

### 7. Separate delivered and cancelled orders

Analyze delivery and review metrics only for delivered orders. Keep cancelled orders in a separate operational metric because:

- They were not delivered.
- Delivery delay calculations may not apply.
- Mixing them could distort average delivery performance.

### 8. Conduct descriptive analysis

Compare experience metrics across:

- Product categories.
- Sellers.
- Customer states.
- Delivery status.
- Freight-cost ranges.
- Payment types.
- Order values.
- Number of installments.

Use counts alongside percentages so that conclusions from small groups are not overstated.

### 9. Investigate factors associated with low reviews

Test whether low reviews are associated with:

- Late delivery.
- Long delivery time.
- High freight costs.
- Multiple sellers.
- Certain product categories.
- Multiple installments.
- Large or low-value purchases.
- Long review response delays.

This investigation is implemented as a separate association-analysis section within the Customer Experience tab. An interactive bar chart compares each group's observed low-review rate with the overall rate, shows 95% confidence intervals and eligible counts, and summarizes the strongest adjusted comparisons in plain language. For factors with many groups, the chart shows the five highest and five lowest rates; the CSV retains every group. The analysis also includes an adjusted logistic regression with customer-clustered standard errors, odds-ratio confidence intervals, and Benjamini-Hochberg adjusted q-values. The complete-case population and omitted records are disclosed. Findings remain observational associations, not proof of causes; review response delay occurs after review creation and cannot explain the original score.

### 10. Prepare for modeling

Create a modeling table containing one row per delivered and reviewed order.

Define the target:

- `1` = review score of 1 or 2.
- `0` = review score of 3, 4, or 5.

Only use features that would be available before or close to delivery. Exclude:

- Actual review score.
- Review text.
- Review timestamp.
- Information that would directly reveal the outcome.
- Features with significant future leakage.

### 11. Create a time-based training split

Sort orders by purchase timestamp. Use older orders for training and newer orders for testing. Avoid a random split because it may expose the model to future information. Reserve part of the training period for validation.

### 12. Preprocess the features

Handle:

- Missing numeric values.
- Missing categories.
- Numeric scaling.
- Categorical encoding.
- Unseen categories in the test period.
- Potential class imbalance.

Store each preprocessing step in a reproducible pipeline.

### 13. Train a baseline model

Begin with logistic regression or a similar interpretable model. Use it to establish baseline performance, identify important model features, and provide a useful benchmark for the neural network.

### 14. Train a TensorFlow/Keras model

Train a feed-forward neural network using:

- Dense layers.
- ReLU activations.
- Dropout regularization.
- Binary cross-entropy loss.
- An Adam optimizer.

Address class imbalance using class weights or an equivalent approach. Use early stopping and retain the best validation model.

### 15. Evaluate the models

Evaluate on the holdout test period using:

- Precision.
- Recall.
- PR-AUC.
- ROC-AUC.
- Confusion matrix.
- Calibration.
- Performance by category or region.

Avoid treating accuracy as the primary result, especially if low reviews are a minority class.

### 16. Select an alert threshold

Test several probability thresholds. Consider:

- Number of alerts generated.
- Support-team workload.
- Number of dissatisfied orders missed.
- False positives.
- Cost of proactive contact.

Choose a threshold based on an explicit operational trade-off, not only the default 0.5 cutoff.

### 17. Test for fairness and stability

Check whether model performance differs by:

- Customer state.
- Product category.
- Order value.
- Freight cost.
- Payment type.

Investigate whether the model disproportionately penalizes specific seller or customer groups. Do not deploy it for automatic penalties unless a qualified review process is in place.

### 18. Design a hypothetical experiment

Propose an A/B test:

- **Control:** Existing support process.
- **Treatment:** Proactive contact for high-risk orders.
- **Primary metric:** Low-review rate or customer support resolution.
- **Guardrail metrics:** Contact fatigue, cancellation rate, and support cost.
- **Unit of randomization:** Order or customer.
- **Required sample size:** Calculate from an appropriate baseline and minimum detectable effect.

Label the experiment as a recommendation or simulation because the Olist dataset contains no randomized experiment.

### 19. Quantify business impact

Create scenarios showing:

- Percentage of low-review orders detected.
- Number of proactive interventions possible.
- Expected reduction in low reviews.
- Support cost.
- Estimated improvement in repeat purchase or retained revenue.
- Benefit-cost ratio.

Use ranges or sensitivity analysis instead of one unsupported exact value.

### 20. Package the project for recruiters

Include:

- A concise README.
- A data dictionary.
- SQL or Python data-modeling logic.
- Exploratory visualizations.
- Baseline and TensorFlow model results.
- Model limitations.
- Dashboard or interactive report.
- Executive summary.
- Reproducible instructions.
- Source links and license notes.

### 21. Write the executive summary

Structure it as:

1. **Business problem**
2. **Key findings**
3. **Most influential factors**
4. **Model performance**
5. **Recommended actions**
6. **Proposed experiment**
7. **Limitations**
8. **Next steps**

Keep the main message focused on decisions, not only technical details.

### Final deliverable

The completed analysis should answer:

- When do customers experience poor outcomes?
- Which factors are associated with low satisfaction?
- Can a model identify likely dissatisfaction without knowing the review?
- Which operational changes are worth testing?
- What should the company measure next?

## Data source

The pipeline downloads the dataset `olistbr/brazilian-ecommerce` through KaggleHub. It loads these eight CSV files:

| Report table | Source file |
| --- | --- |
| `orders` | `olist_orders_dataset.csv` |
| `items` | `olist_order_items_dataset.csv` |
| `payments` | `olist_order_payments_dataset.csv` |
| `reviews` | `olist_order_reviews_dataset.csv` |
| `customers` | `olist_customers_dataset.csv` |
| `products` | `olist_products_dataset.csv` |
| `sellers` | `olist_sellers_dataset.csv` |
| `category_translation` | `product_category_name_translation.csv` |

The `geolocation` table is used separately for ZIP-prefix coverage in the relationship overview. Only its ZIP-prefix column is read; the full, large lookup is not included in the eight-table quality profile.

## Run the pipeline

From the repository root, create and activate a virtual environment, install the listed dependencies, and run the processing script:

```powershell
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
python src\run_customer_experience_pipeline.py
```

The script downloads the dataset if it is not already available in the KaggleHub cache. It builds the quality report, one-row-per-order feature dataset, customer-experience metrics, and grouped customer-experience analysis, then exports the reports and CSVs.

## Reports and investigation files

The combined, project-wide HTML report is written to `reports\olist_customer_experience_report.html`. Its tabs contain dataset relationships, data quality, the order-level analytical dataset, and customer-experience metrics; later project stages can add their outputs as additional tabs.

Supporting exports are organized under `reports\data_relationships_and_quality\`:

| Path | Contents |
| --- | --- |
| `data_relationships\data_relationships.csv` | Relationship descriptions and observed dataset summaries |
| `data_relationships\relationship_match_coverage.csv` | Matched and total records, with coverage percentage, for each relationship |
| `data_quality\data_relationship_and_quality.txt` | Readable quality report |
| `data_quality\data_relationship_and_quality.json` | Structured quality report data |
| `data_quality\data_quality_findings.csv` | Combined findings export with finding details and affected-record fields |
| `data_quality\duplicate_primary_key.csv` | Original affected rows from the table with duplicate primary keys |
| `data_quality\unmatched_foreign_key.csv` | Original affected rows with unmatched foreign-key values |
| `data_quality\timestamp_order_violation.csv` | Original affected order rows with timestamp-order violations |

The relationship CSVs export the relationship summaries and coverage metrics shown in the HTML report; they do not contain joined source records. The three finding-specific quality CSVs contain only the original source-table columns. They are sorted by the table's primary key: `review_id`, `product_id`, or `order_id`, respectively. The timestamp file combines the affected rows from both timestamp checks without duplicating an order that violates both.

The HTML report's first tab maps the main dataset relationships and shows match-coverage bars, followed by summaries of repeat customers, order items, product-category translations, seller activity, payment behavior, review scores by order status, and customer/seller ZIP-prefix coverage. The second tab contains the quality findings, examples, dataset profiles, order-status counts, metric-readiness coverage, and documented cleaning decisions. The third tab summarizes the order-level feature dataset, defines its derived fields, and links to the CSV export. The fourth tab presents overall customer-experience metrics, an interactive grouped-comparison chart, and a separate potential-root-causes association analysis with an interactive low-review rate chart and links to the order-level metrics and analysis CSVs.

## Order-level analytical dataset

The pipeline creates `data\processed\order_level_features.csv`, with one row per order. It retains the order columns and adds aggregated item, payment, customer-state, and latest-review fields. Item and payment records are aggregated separately before joining to orders to prevent their multiple rows from multiplying each other.

- Item count is the number of item rows; item value and freight are summed; seller and product counts are distinct counts.
- The main product category is the category with the most item rows, with ties resolved by total item value and then alphabetically. English translations are used when available; otherwise the original category name is retained.
- Payment value is summed, maximum installments are retained, and the main payment type is the type with the largest summed value, with alphabetical tie-breaking.
- The latest review is selected by creation date, then answer timestamp; exact ties use source-row order. All selected review fields are prefixed with `latest_`. Review fields are outcomes, so they should not be used as predictors when the target is review score.
- Orders without item or payment records remain in the dataset. Their corresponding counts and totals are zero; missing values within existing source rows remain missing.

The source tables are not modified. The exported table is an analytical feature dataset, not a cleaned replacement for the source data.

## Customer-experience metrics

The pipeline creates `data\processed\customer_experience_metrics.csv`, retaining the order-level fields and adding per-order metric columns. The fourth HTML tab reports the overall values and the records used for each calculation.

| Metric | Definition |
| --- | --- |
| Low-review rate | Delivered orders with an integer review score of 1 or 2 divided by delivered orders with a valid integer score from 1 to 5. |
| Average review score | Mean valid review score among delivered orders with a score. |
| On-time delivery rate | Delivered orders arriving on or before the estimated timestamp divided by delivered orders with both timestamps. |
| Late-delivery rate | Delivered orders arriving after the estimate divided by delivered orders with both timestamps. |
| Cancellation rate | Cancelled orders divided by all orders with a known status. |
| Average delivery delay | Mean positive lateness, in days, among delivered orders arriving after the estimate. |
| Delivery time from purchase to arrival | Mean elapsed days between purchase and arrival among delivered orders with both timestamps. |
| Freight value share of order value | Mean per-order freight share, calculated as freight divided by item value plus freight, for orders with a positive combined value. |
| Repeat-order rate | Distinct `customer_unique_id` values with more than one order divided by distinct `customer_unique_id` values with at least one order. |

## Customer-experience group comparisons

The pipeline creates `data\processed\customer_experience_analysis.csv` with one row per group and counts, metric-specific denominators, rates, and averages. Product categories use the order's main category. Sellers are summarized from distinct order-seller pairs, so orders containing multiple sellers appear in each corresponding seller group and seller counts overlap. Freight-cost ranges use total order freight; order-value ranges use total item value plus freight. Both use quartiles calculated from the data, with tied cut points collapsed. Repeat-customer rates are calculated within each group using distinct `customer_unique_id` values.

The HTML report lets readers select a grouping, metric, and minimum eligible sample size. It compares up to five highest and five lowest groups without repeating groups when fewer than ten are eligible, shows the overall benchmark, and provides metric-specific counts on hover or keyboard focus. The CSV retains every group for detailed analysis.

The CSV adds `low_review_flag`, `cancellation_flag`, `on_time_delivery_flag`, `late_delivery_flag`, `delivery_delay_days`, `delivery_time_days`, `freight_share_of_order_value`, and `repeat_customer_flag`. Flags are missing when the order is outside the metric's eligible population or the necessary values are unavailable. The delivery-time calculation uses all delivered orders with parseable purchase and arrival timestamps; unusual durations remain in the data and are flagged separately by data-quality checks.

These are descriptive measures, not causal findings. The exported metrics table is not model-ready: build a separate delivered-and-reviewed modeling table, use review score only to define the target, and exclude review outcomes and other information unavailable at prediction time.

## Potential root-cause association analysis

The pipeline creates `data\processed\customer_experience_associations.csv`. For delivered orders with valid review scores, it compares low-review rates (scores 1–2) across late-delivery status, delivery-time quartiles, freight-cost quartiles, seller count, product category, installment count, order-value quartiles, and review-response-delay quartiles. Rates include eligible counts and 95% Wilson confidence intervals. The report displays groups with at least 30 eligible orders; the CSV retains every group.

The adjusted logistic regression includes all listed factors and uses customer-clustered standard errors based on `customer_unique_id`. It reports odds ratios against each factor's reference group and Benjamini-Hochberg adjusted q-values. Product-category groups with fewer than 100 eligible orders, including sparse missing-category rows, are combined for the regression only. Orders missing one or more model factors or a stable customer identity are excluded from the complete-case model, and the report gives the excluded count. Zero or missing installment counts are excluded from that comparison. An odds ratio above 1 means higher odds of a low review relative to the reference, not a percentage-point increase.

This is observational data: the results can identify associations, but cannot establish that a factor caused a review. Review-response delay is measured after review creation, so it cannot be interpreted as causing the original review score. The adjusted analysis requires `statsmodels`, listed in `requirements.txt`.

## Data quality checks and recommended cleaning approach

The report checks missing and invalid timestamps, missing review scores, duplicate order IDs, exact duplicate rows, repeated `(review_id, order_id)` pairs, recognized and cancelled order statuses, numeric ranges, and timestamp order. Reused `review_id` values across different orders are reported as identifier collisions, not automatically treated as duplicate review records.

The report also lists eligible and complete record counts for the proposed low-review, review-score, delivery, cancellation, freight-share, and repeat-order metrics. These counts measure required-value availability, not overall validity; review the findings before using a metric. The recommended data-handling section separates each action from its rationale:

| Area | Recommendation | Reason |
| --- | --- | --- |
| Source records | Preserve source rows and columns during profiling. | Dropping or imputing data before understanding it could hide quality issues. |
| Missing values | Leave missing timestamps and scores unchanged, then use only records with the values each metric or model needs. | This avoids distorting results or creating unsupported labels. |
| Order status | Report cancelled orders separately and leave them out of delivery metrics. | Cancelled orders were not delivered and have no delivery outcome to measure. |
| Review records | Do not deduplicate on `review_id` alone; investigate exact duplicate rows and repeated `(review_id, order_id)` pairs. | The same review ID can occur on different orders. |
| Invalid values | Investigate negative prices and delivery durations below zero or above 90 days before changing or removing records. | These may be data errors or unusual valid cases; 90 days is a screening threshold, not an automatic exclusion rule. |
| Model predictors | Leave review scores, review text, and review timestamps out of predictors. | They reveal the outcome or information recorded after the prediction point. |

### Findings in the source snapshot

The latest generated report covers 550,759 rows across eight tables and contains nine findings: one error and eight warnings. Counts are regenerated from the downloaded data each run.

| Severity | Table | Finding | Affected rows | Description |
| --- | --- | --- | ---: | --- |
| Error | `reviews` | Duplicate primary key (`review_id`) | 1,603 | A `review_id` expected to identify one row appears in multiple review records. |
| Warning | `orders` | Missing `order_approved_at` | 160 | Missing timestamps are reviewed by order status and metric requirements. |
| Warning | `orders` | Missing `order_delivered_carrier_date` | 1,783 | Some orders have no carrier handoff timestamp. |
| Warning | `orders` | Missing `order_delivered_customer_date` | 2,965 | Some orders have no arrival timestamp; many are not delivered. |
| Warning | `orders` | Delivered orders without valid review score | 646 | No score is linked, so these orders cannot be labeled for low-review modeling. |
| Warning | `products` | Unmatched foreign key (`product_category_name`) | 13 | Product category values have no match in the category translation table. |
| Warning | `orders` | Timestamp order violation | 1,359 | `order_approved_at` is later than `order_delivered_carrier_date`. |
| Warning | `orders` | Timestamp order violation | 23 | `order_delivered_carrier_date` is later than `order_delivered_customer_date`. |
| Warning | `orders` | Purchase-to-arrival duration outside 0-90 days | 77 | Flagged for inspection; records are not automatically removed or corrected. |

### What the duplicate review IDs show

The 1,603 affected review rows contain 789 repeated `review_id` values. In the loaded dataset, each repeated ID is associated with different orders and customers. There are no exact duplicate review rows, and no repeated `(review_id, order_id)` pairs. This shows that the repeated IDs identify distinct review records in this dataset, rather than duplicate copies of the same rows.

This finding is useful for distinguishing repeated identifiers from redundant records and for tracing each review to its associated order. The `(review_id, order_id)` pair is unique in the loaded dataset. Reviews are associated with orders, and an order can contain multiple `order_item_id` rows; consequently, joining reviews to order items can repeat review details once per item. That join behavior is separate from the repeated IDs already present in the reviews table. Product IDs and categories from the associated orders provide additional context for investigating the repeated IDs, but do not by themselves establish why the IDs were reused.

### What the unmatched product categories show

Thirteen product rows have a non-null `product_category_name` with no matching entry in `category_translation.product_category_name`. The example value in the report is `pc_gamer`. Because the reference table contains English translations, an unmatched value can indicate an untranslated category rather than an invalid product. The product IDs and original category values remain available.

This finding matters for analyses grouped by translated English category: an inner join to the translation table can omit these products, while a left join can leave their translated category blank. Product-level analyses that do not depend on the English translation are not affected by this category lookup mismatch.

### What the timestamp violations show

The report finds 1,359 orders where `order_approved_at` is later than `order_delivered_carrier_date`, and 23 orders where `order_delivered_carrier_date` is later than `order_delivered_customer_date`. Together, these findings appear in 1,382 affected order rows in `timestamp_order_violation.csv`. The timestamps conflict with the expected event sequence, but the finding alone does not establish which timestamp is incorrect.

The affected rows are relevant to calculations of the corresponding elapsed times: approval-to-carrier for the first finding, and carrier-to-customer for the second. They may also affect analyses that require a valid event sequence. Order counts or product-level analyses that do not use these timestamp relationships are not directly affected by these findings. The pipeline preserves the original rows and timestamps without correcting or removing them.

## Project status and next steps

- The quality checks and investigation exports are implemented in [`src/data_quality.py`](src/data_quality.py).
- Order-level aggregation is implemented in [`src/order_level_dataset.py`](src/order_level_dataset.py).
- Customer-experience metric calculations are implemented in [`src/customer_experience_metrics.py`](src/customer_experience_metrics.py).
- Dataset loading, report generation, and feature export are implemented in [`src/run_customer_experience_pipeline.py`](src/run_customer_experience_pipeline.py).
- No source rows are removed or corrected; findings trigger investigation, not automatic cleaning.
- The source and derived datasets are processed with Pandas; order-level features, customer-experience measures, grouped comparisons, and low-review associations are exported to the corresponding CSVs in `data\processed\`.
- The next step is preparing a leakage-safe modeling table and evaluating a time-based prediction approach.
