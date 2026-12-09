'''Downloads Olist datasets, generates quality reports, and builds order-level features.

Inputs:
    KaggleHub's Olist dataset and its CSV files.
Outputs:
    A processing log, project-wide HTML report, organized relationship and quality exports,
    order-level feature and metric CSVs, grouped comparisons, and low-review
    association analysis.
'''

import kagglehub
import pandas as pd
import logging
from pathlib import Path
if __package__:
    from .data_quality import build_data_quality_check
    from .report_file_writer import write_report_files
    from .data_relationships import establish_dataset_relationships
    from .customer_experience_metrics import build_customer_experience_metrics
    from .customer_experience_analysis import (
        CUSTOMER_EXPERIENCE_ANALYSIS_COLUMNS,
        build_customer_experience_analysis,
    )
    from .customer_experience_associations import (
        CUSTOMER_EXPERIENCE_ASSOCIATION_COLUMNS,
        build_customer_experience_associations,
    )
    from .order_level_dataset import build_order_level_dataset
else:
    from data_quality import build_data_quality_check
    from report_file_writer import write_report_files
    from data_relationships import establish_dataset_relationships
    from customer_experience_metrics import build_customer_experience_metrics
    from customer_experience_analysis import (
        CUSTOMER_EXPERIENCE_ANALYSIS_COLUMNS,
        build_customer_experience_analysis,
    )
    from customer_experience_associations import (
        CUSTOMER_EXPERIENCE_ASSOCIATION_COLUMNS,
        build_customer_experience_associations,
    )
    from order_level_dataset import build_order_level_dataset

logger = logging.getLogger(__name__)

# Configure a file log for this processing run.
logging.basicConfig(filename='logger.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logger.info("===================== Running Customer Experience Pipeline =====================")

# Step 1: Download the complete dataset folder from KaggleHub.
path = kagglehub.dataset_download("olistbr/brazilian-ecommerce")
logger.info("Path to dataset files: %s", path)
dataset_dir = Path(path)

# Load one named CSV from the downloaded dataset folder.
def load_dataset_files(dataset_dir, filename):
    '''Loads a named CSV file from the downloaded KaggleHub dataset directory.

    Args:
        dataset_dir: Path to the directory containing the downloaded dataset files.
        filename: Name of the CSV file to load.

    Returns:
        A pandas DataFrame containing the CSV data.

    Raises:
        FileNotFoundError: If the requested CSV file is not in the dataset directory.
    '''
    logger.info("Loading dataset file %s.", filename)
    file_path = dataset_dir / filename
    if not file_path.is_file():
        raise FileNotFoundError(f"Dataset file not found: {file_path}")
    return pd.read_csv(file_path)
    
# Map each source CSV filename to its logical table name.
dataset_to_name_dict = {
    "olist_orders_dataset.csv": "orders",
    "olist_order_items_dataset.csv": "items",
    "olist_order_payments_dataset.csv": "payments",
    "olist_order_reviews_dataset.csv": "reviews",
    "olist_customers_dataset.csv": "customers",
    "olist_products_dataset.csv": "products",
    "olist_sellers_dataset.csv": "sellers",
    "product_category_name_translation.csv": "category_translation",
}

# Step 2: Load the source tables and retain filenames for the report.
all_datasets = {}
dataset_filenames = {}
for filename, variablename in dataset_to_name_dict.items():
    dataset = load_dataset_files(dataset_dir, filename)
    all_datasets[variablename] = dataset
    dataset_filenames[variablename] = filename
    if dataset.empty:
        logger.warning("Dataset file %s is empty.", filename)

# Load only ZIP prefixes from the large geolocation lookup for the relationship overview.
geolocation_path = dataset_dir / "olist_geolocation_dataset.csv"
if not geolocation_path.is_file():
    raise FileNotFoundError(f"Dataset file not found: {geolocation_path}")
geolocation_zip_prefixes = set(
    pd.read_csv(
        geolocation_path,
        usecols=["geolocation_zip_code_prefix"],
    )["geolocation_zip_code_prefix"].dropna()
)

# Step 3: Establish and quantify the relationships between source datasets.
relationship_analysis = establish_dataset_relationships(
    all_datasets,
    geolocation_zip_prefixes,
)

# Step 4: Build data-quality checks before deriving analytical features.
report = build_data_quality_check(all_datasets, dataset_dir, dataset_filenames)

# Step 5: Aggregate source tables to one row per order.
order_level_dataset = build_order_level_dataset(all_datasets)

# Step 6: Calculate descriptive customer-experience metrics.
customer_experience_metrics, customer_experience_summary = (
    build_customer_experience_metrics(all_datasets, order_level_dataset)
)
logger.info(
    "Calculated %s customer-experience summary metrics.",
    len(customer_experience_summary),
)

# Step 7: Compare experience outcomes across customer, order, and seller groups.
customer_experience_analysis = build_customer_experience_analysis(
    all_datasets,
    customer_experience_metrics,
)
logger.info(
    "Calculated %s grouped customer-experience comparison rows.",
    len(customer_experience_analysis["summary_rows"]),
)

# Step 8: Test low-review associations across potential order and delivery factors.
customer_experience_associations = build_customer_experience_associations(
    all_datasets,
    customer_experience_metrics,
)
logger.info(
    "Calculated %s customer-experience association rows from %s complete-case orders.",
    len(customer_experience_associations["summary_rows"]),
    customer_experience_associations["model_summary"]["model_orders"],
)

# Step 9: Save the analytical datasets for later analysis and modeling.
processed_data_dir = Path(__file__).resolve().parent.parent / "data" / "processed"
processed_data_dir.mkdir(parents=True, exist_ok=True)
order_level_dataset_path = processed_data_dir / "order_level_features.csv"
order_level_dataset.to_csv(
    order_level_dataset_path,
    index=False,
    encoding="utf-8-sig",
)
logger.info(
    "Order-level feature dataset written to %s (%s orders).",
    order_level_dataset_path,
    f"{len(order_level_dataset):,}",
)
customer_experience_metrics_path = (
    processed_data_dir / "customer_experience_metrics.csv"
)
customer_experience_metrics.to_csv(
    customer_experience_metrics_path,
    index=False,
    encoding="utf-8-sig",
)
logger.info(
    "Customer-experience metrics dataset written to %s (%s orders).",
    customer_experience_metrics_path,
    f"{len(customer_experience_metrics):,}",
)
customer_experience_analysis_path = (
    processed_data_dir / "customer_experience_analysis.csv"
)
pd.DataFrame(
    customer_experience_analysis["summary_rows"],
    columns=CUSTOMER_EXPERIENCE_ANALYSIS_COLUMNS,
).to_csv(
    customer_experience_analysis_path,
    index=False,
    encoding="utf-8-sig",
)
logger.info(
    "Grouped customer-experience analysis written to %s (%s groups).",
    customer_experience_analysis_path,
    f"{len(customer_experience_analysis['summary_rows']):,}",
)
customer_experience_associations_path = (
    processed_data_dir / "customer_experience_associations.csv"
)
pd.DataFrame(
    customer_experience_associations["summary_rows"],
    columns=CUSTOMER_EXPERIENCE_ASSOCIATION_COLUMNS,
).to_csv(
    customer_experience_associations_path,
    index=False,
    encoding="utf-8-sig",
)
logger.info(
    "Customer-experience association analysis written to %s (%s comparisons).",
    customer_experience_associations_path,
    f"{len(customer_experience_associations['summary_rows']):,}",
)

# Step 10: Write report files and generate the HTML views.
report_paths = write_report_files(
    report=report,
    output_dir=Path(__file__).resolve().parent.parent / "reports",
    datasets=all_datasets,
    relationship_analysis=relationship_analysis,
    order_level_dataset=order_level_dataset,
    order_level_dataset_path=order_level_dataset_path,
    customer_experience_summary=customer_experience_summary,
    customer_experience_metrics_path=customer_experience_metrics_path,
    customer_experience_analysis=customer_experience_analysis,
    customer_experience_analysis_path=customer_experience_analysis_path,
    customer_experience_associations=customer_experience_associations,
    customer_experience_associations_path=customer_experience_associations_path,
)
logger.info(
    "Data quality reports written to %s",
    ", ".join(str(report_path) for report_path in report_paths),
)
logger.info(
    "Quality checks found %s errors and %s warnings.",
    report["summary"]["issues_by_severity"]["error"],
    report["summary"]["issues_by_severity"]["warning"],
)

logger.info("===================== Customer Experience Pipeline Completed =====================")