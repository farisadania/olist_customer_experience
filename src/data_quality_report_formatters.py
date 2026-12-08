'''Formats shared plain-language context for data-quality findings.'''

import logging


logger = logging.getLogger(__name__)
MAX_IMPLAUSIBLE_DELIVERY_DAYS = 90


def _format_issue_example(issue):
    '''Formats a finding's example fields or values as a short readable sentence.

    Args:
        issue: Quality finding that may contain example key or field values.

    Returns:
        A readable example description, or an empty string when no example exists.
    '''
    logger.info("Formatting example for %s finding.", issue.get("check", "unknown"))
    if issue["check"] == "missing_timestamp_values":
        return f"Missing timestamp: {', '.join(issue.get('columns', []))}."
    if issue["check"] == "missing_review_scores":
        return "review_score is missing."
    if issue["check"] == "delivered_orders_without_valid_review_score":
        return "No valid review score is linked to this delivered order."
    if issue["check"] == "unexpected_order_status":
        return issue.get("details", "Unrecognized order status.")
    if issue["check"] == "delivery_duration_out_of_range":
        return f"Duration is outside 0-{MAX_IMPLAUSIBLE_DELIVERY_DAYS} days."
    # Show the duplicate primary-key column names without exposing the key values here.
    if "duplicate_key_example" in issue:
        return ", ".join(issue["duplicate_key_example"])

    # Describe the unmatched value and the table where a match was expected.
    if "foreign_key_example" in issue:
        example = issue["foreign_key_example"]
        return (
            f"Example: {example['column']}={example['value']!r} has no match in "
            f"{example['reference']}."
        )

    # Show the two timestamp values in the unexpected order.
    if "timestamp_example" in issue:
        example = issue["timestamp_example"]
        return (
            f"Example: {example['earlier_column']}={example['earlier_value']} "
            f"is later than {example['later_column']}={example['later_value']}."
        )

    return ""
