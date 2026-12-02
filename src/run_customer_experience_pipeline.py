'''Downloads Olist datasets, generates quality reports, and builds order-level features.

Inputs:
    KaggleHub's Olist dataset and its CSV files.
Outputs:
    A processing log, project-wide HTML report, organized relationship and quality exports,
    and an order-level feature CSV.
'''

import kagglehub
import pandas as pd
import logging
from pathlib import Path
if __package__:
    from .data_quality_report import build_cleaning_report, write_cleaning_report
    from .order_level_features import build_order_level_dataset
else:
    from data_quality_report import build_cleaning_report, write_cleaning_report
    from order_level_features import build_order_level_dataset

logger = logging.getLogger(__name__)

# Configure a file log for this processing run.
logging.basicConfig(filename='customer_experience_pipeline.log', level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
logging.info("===================== Running Customer Experience Pipeline =====================")

# Download the complete dataset folder from KaggleHub.
path = kagglehub.dataset_download("olistbr/brazilian-ecommerce")
logging.info(f"Path to dataset files: {path}")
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

# Load each source table and retain its filename for the report.
all_datasets = {}
dataset_filenames = {}
for filename, variablename in dataset_to_name_dict.items():
    dataset = load_dataset_files(dataset_dir, filename)
    all_datasets[variablename] = dataset
    dataset_filenames[variablename] = filename
    if dataset.empty:
        logging.warning(f"Dataset file {filename} is empty.")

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

# Build the source quality report before creating the derived feature dataset.
report = build_cleaning_report(all_datasets, dataset_dir, dataset_filenames)
order_level_dataset = build_order_level_dataset(all_datasets)
processed_data_dir = Path(__file__).resolve().parent.parent / "data" / "processed"
processed_data_dir.mkdir(parents=True, exist_ok=True)
order_level_dataset_path = processed_data_dir / "order_level_features.csv"
order_level_dataset.to_csv(
    order_level_dataset_path,
    index=False,
    encoding="utf-8-sig",
)
logging.info(
    f"Order-level feature dataset written to {order_level_dataset_path} "
    f"({len(order_level_dataset):,} orders)."
)

# Generate the project report with all three views.
report_paths = write_cleaning_report(
    report=report,
    output_dir=Path(__file__).resolve().parent.parent / "reports",
    datasets=all_datasets,
    order_level_dataset=order_level_dataset,
    order_level_dataset_path=order_level_dataset_path,
    geolocation_zip_prefixes=geolocation_zip_prefixes,
)
logging.info(f"Data quality reports written to {', '.join(str(report_path) for report_path in report_paths)}")
logging.info(
    f"Quality checks found {report['summary']['issues_by_severity']['error']} errors "
    f"and {report['summary']['issues_by_severity']['warning']} warnings."
)

logging.info("===================== Customer Experience Pipeline Completed =====================")