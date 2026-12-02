'''Builds an order-grain analytical dataset from the Olist source tables.

Inputs:
    A mapping of source table names to their DataFrames.
Outputs:
    One row per order with item, payment, customer, and latest-review features.
'''

import logging
from functools import wraps

import pandas as pd


logger = logging.getLogger(__name__)


def _log_exceptions(function):
    logger.info("Configuring exception logging for %s.", function.__name__)

    @wraps(function)
    def wrapper(*args, **kwargs):
        logger.info("Running %s.", function.__name__)
        try:
            return function(*args, **kwargs)
        except Exception:
            logger.exception("%s failed", function.__name__)
            raise

    return wrapper


@_log_exceptions
def _require_columns(datasets, required_columns):
    '''Raises a clear error if a required table or column is missing.

    Args:
        datasets: Mapping of table names to DataFrames.
        required_columns: Mapping of table names to required column names.

    Returns:
        None.
    '''
    logger.info("Checking for required tables and columns.")
    for table, columns in required_columns.items():
        if table not in datasets:
            raise ValueError(f"Required dataset is missing: {table}")
        missing_columns = [
            column for column in columns if column not in datasets[table].columns
        ]
        if missing_columns:
            raise ValueError(f"{table} is missing required columns: {missing_columns}")


@_log_exceptions
def _require_unique_key(dataframe, table, column):
    '''Ensures a lookup table cannot multiply records during a join.

    Args:
        dataframe: The lookup DataFrame.
        table: Name of the lookup table for error messages.
        column: Expected unique key column.

    Returns:
        None.
    '''
    logger.info("Checking uniqueness of %s.%s.", table, column)
    duplicate_keys = dataframe[column].dropna().duplicated(keep=False)
    if duplicate_keys.any():
        raise ValueError(f"{table}.{column} must be unique to preserve one row per order.")


@_log_exceptions
def _aggregate_items(items):
    '''Aggregates item counts, values, sellers, and products by order.

    Args:
        items: Source order-items DataFrame.

    Returns:
        A DataFrame with one item summary row per order.
    '''
    logger.info("Aggregating item-level features.")
    return items.groupby("order_id", as_index=False, sort=False).agg(
        item_count=("order_item_id", "size"),
        total_item_value=("price", lambda values: values.sum(min_count=1)),
        total_freight_value=("freight_value", lambda values: values.sum(min_count=1)),
        seller_count=("seller_id", "nunique"),
        product_count=("product_id", "nunique"),
    )


@_log_exceptions
def _aggregate_main_category(items, products, category_translation):
    '''Chooses each order's most common translated product category.

    Ties are resolved by total item value, then alphabetically. Untranslated
    categories retain their original category name.

    Args:
        items: Source order-items DataFrame.
        products: Source products DataFrame.
        category_translation: Source category-translation DataFrame.

    Returns:
        A DataFrame with at most one main category row per order.
    '''
    logger.info("Aggregating main product categories.")
    product_categories = products[["product_id", "product_category_name"]].merge(
        category_translation[
            ["product_category_name", "product_category_name_english"]
        ].dropna(subset=["product_category_name"]),
        how="left",
        on="product_category_name",
        validate="many_to_one",
        sort=False,
    )
    product_categories["main_product_category"] = (
        product_categories["product_category_name_english"].fillna(
            product_categories["product_category_name"]
        )
    )
    item_categories = items[
        ["order_id", "order_item_id", "product_id", "price"]
    ].merge(
        product_categories[["product_id", "main_product_category"]],
        how="left",
        on="product_id",
        validate="many_to_one",
        sort=False,
    )
    category_summary = (
        item_categories.dropna(subset=["main_product_category"])
        .groupby(
            ["order_id", "main_product_category"],
            as_index=False,
            sort=False,
        )
        .agg(
            category_item_count=("order_item_id", "size"),
            category_item_value=("price", lambda values: values.sum(min_count=1)),
        )
        .sort_values(
            [
                "order_id",
                "category_item_count",
                "category_item_value",
                "main_product_category",
            ],
            ascending=[True, False, False, True],
            na_position="last",
            kind="stable",
        )
        .drop_duplicates("order_id", keep="first")
    )
    return category_summary[["order_id", "main_product_category"]]


@_log_exceptions
def _aggregate_payments(payments):
    '''Aggregates payment amount, maximum installments, and leading payment type.

    Payment-type ties are resolved alphabetically after summing payment value
    by type within each order.

    Args:
        payments: Source order-payments DataFrame.

    Returns:
        A DataFrame with one payment summary row per order.
    '''
    logger.info("Aggregating payment-level features.")
    payment_summary = payments.groupby(
        "order_id",
        as_index=False,
        sort=False,
    ).agg(
        payment_value=("payment_value", lambda values: values.sum(min_count=1)),
        max_installments=("payment_installments", "max"),
    )
    payment_type_summary = (
        payments.dropna(subset=["payment_type"])
        .groupby(["order_id", "payment_type"], as_index=False, sort=False)
        .agg(
            payment_type_value=(
                "payment_value",
                lambda values: values.sum(min_count=1),
            )
        )
        .sort_values(
            ["order_id", "payment_type_value", "payment_type"],
            ascending=[True, False, True],
            na_position="last",
            kind="stable",
        )
        .drop_duplicates("order_id", keep="first")
        [["order_id", "payment_type"]]
        .rename(columns={"payment_type": "main_payment_type"})
    )
    return payment_summary.merge(
        payment_type_summary,
        how="left",
        on="order_id",
        validate="one_to_one",
        sort=False,
    )


@_log_exceptions
def _select_latest_reviews(reviews):
    '''Selects at most one review per order using review timestamps.

    Rows are ranked by latest creation time, latest answer time, then original
    source-row order. Duplicate review IDs across different orders are retained.

    Args:
        reviews: Source order-reviews DataFrame.

    Returns:
        A DataFrame with prefixed review columns and at most one row per order.
    '''
    logger.info("Selecting the latest review for each order.")
    review_rows = reviews.copy()
    review_rows["_source_row_order"] = range(len(review_rows))
    review_rows["_creation_sort"] = pd.to_datetime(
        review_rows["review_creation_date"],
        errors="coerce",
    )
    review_rows["_answer_sort"] = pd.to_datetime(
        review_rows["review_answer_timestamp"],
        errors="coerce",
    )
    review_rows = (
        review_rows.sort_values(
            ["_creation_sort", "_answer_sort", "_source_row_order"],
            ascending=[False, False, True],
            na_position="last",
            kind="stable",
        )
        .drop_duplicates("order_id", keep="first")
    )
    review_columns = [
        "review_id",
        "review_score",
        "review_comment_title",
        "review_comment_message",
        "review_creation_date",
        "review_answer_timestamp",
    ]
    return review_rows[["order_id", *review_columns]].rename(
        columns={column: f"latest_{column}" for column in review_columns}
    )


@_log_exceptions
def build_order_level_dataset(datasets):
    '''Creates a one-row-per-order analytical DataFrame.

    Item and payment records are aggregated separately before joining, which
    avoids multiplying values when an order has multiple rows in both tables.

    Args:
        datasets: Mapping containing orders, items, payments, reviews, customers,
            products, and category_translation DataFrames.

    Returns:
        A DataFrame retaining all order columns and adding order-level features.

    Raises:
        ValueError: If required data is missing or lookup keys could multiply orders.
        RuntimeError: If the resulting DataFrame does not contain one row per order.
    '''
    logger.info("Building the order-level analytical dataset.")
    required_columns = {
        "orders": ["order_id", "customer_id"],
        "items": [
            "order_id",
            "order_item_id",
            "product_id",
            "seller_id",
            "price",
            "freight_value",
        ],
        "payments": [
            "order_id",
            "payment_type",
            "payment_installments",
            "payment_value",
        ],
        "reviews": [
            "order_id",
            "review_id",
            "review_score",
            "review_comment_title",
            "review_comment_message",
            "review_creation_date",
            "review_answer_timestamp",
        ],
        "customers": ["customer_id", "customer_state"],
        "products": ["product_id", "product_category_name"],
        "category_translation": [
            "product_category_name",
            "product_category_name_english",
        ],
    }
    _require_columns(datasets, required_columns)

    orders = datasets["orders"]
    if orders["order_id"].isna().any():
        raise ValueError("orders.order_id cannot contain null values.")
    _require_unique_key(orders, "orders", "order_id")
    _require_unique_key(datasets["customers"], "customers", "customer_id")
    _require_unique_key(datasets["products"], "products", "product_id")
    _require_unique_key(
        datasets["category_translation"],
        "category_translation",
        "product_category_name",
    )
    for table in ("items", "payments", "reviews"):
        if datasets[table]["order_id"].isna().any():
            raise ValueError(f"{table}.order_id cannot contain null values.")

    # Aggregate child tables independently so item and payment rows cannot multiply.
    item_aggregates = _aggregate_items(datasets["items"])
    payment_aggregates = _aggregate_payments(datasets["payments"])
    order_features = orders.merge(
        datasets["customers"][["customer_id", "customer_state"]],
        how="left",
        on="customer_id",
        validate="many_to_one",
        sort=False,
    )

    has_item_rows = order_features["order_id"].isin(item_aggregates["order_id"])
    order_features = order_features.merge(
        item_aggregates,
        how="left",
        on="order_id",
        validate="one_to_one",
        sort=False,
    )
    for column in ("item_count", "seller_count", "product_count"):
        order_features[column] = order_features[column].fillna(0).astype("int64")
    for column in ("total_item_value", "total_freight_value"):
        order_features.loc[~has_item_rows, column] = 0

    order_features = order_features.merge(
        _aggregate_main_category(
            datasets["items"],
            datasets["products"],
            datasets["category_translation"],
        ),
        how="left",
        on="order_id",
        validate="one_to_one",
        sort=False,
    )

    has_payment_rows = order_features["order_id"].isin(
        payment_aggregates["order_id"]
    )
    order_features = order_features.merge(
        payment_aggregates,
        how="left",
        on="order_id",
        validate="one_to_one",
        sort=False,
    )
    order_features.loc[~has_payment_rows, "payment_value"] = 0
    order_features = order_features.merge(
        _select_latest_reviews(datasets["reviews"]),
        how="left",
        on="order_id",
        validate="one_to_one",
        sort=False,
    )

    if len(order_features) != len(orders) or not order_features["order_id"].is_unique:
        raise RuntimeError("Order-level dataset must retain one row per order.")
    return order_features
