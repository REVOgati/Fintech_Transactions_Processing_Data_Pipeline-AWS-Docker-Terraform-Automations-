"""
FinTech Transaction Processing Worker (Phase 2)
-----------------------------------------------
Long-running SQS consumer that processes uploaded transaction batches:
  1. Polls SQS (`fintech-cloud-pipeline-txn-process-queue`)
  2. Parses the SNS-wrapped S3 ObjectCreated event
  3. Downloads the raw JSON batch from S3
  4. For each transaction:
       - Validates schema (missing fields, negative amount, invalid currency)
       - Checks DynamoDB (`transaction_status`) for idempotency (duplicate prevention)
       - Evaluates fraud rules (high amount >= 150,000 or blacklisted merchant)
       - Writes outcomes to DynamoDB (`transaction_status`, `fraud_alerts`)
  5. Writes clean records to S3 `processed` bucket and bad records to S3 `quarantine`
  6. Deletes the SQS message ONLY after successful processing (otherwise retries -> DLQ)

Usage (from repo root, with LocalStack env vars exported):
    python src/worker/worker.py
"""

import json
import os
import sys
import time
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any, Dict, List, Tuple
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

# =============================================================================
# Configuration (overridable via environment variables for Docker / real AWS)
# =============================================================================
ENDPOINT_URL = os.getenv("LOCALSTACK_ENDPOINT", "http://localhost:4566")
AWS_REGION = os.getenv("AWS_DEFAULT_REGION", "us-east-1")

PROJECT_PREFIX = os.getenv("PROJECT_PREFIX", "fintech-cloud-pipeline")
PROCESSED_BUCKET = os.getenv("PROCESSED_BUCKET", f"{PROJECT_PREFIX}-processed-transactions")
QUARANTINE_BUCKET = os.getenv("QUARANTINE_BUCKET", f"{PROJECT_PREFIX}-quarantine-transactions")
QUEUE_URL = os.getenv(
    "QUEUE_URL",
    f"http://sqs.{AWS_REGION}.localhost.localstack.cloud:4566/000000000000/{PROJECT_PREFIX}-txn-process-queue",
)

TXN_STATUS_TABLE = os.getenv("TXN_STATUS_TABLE", "transaction_status")
FRAUD_ALERTS_TABLE = os.getenv("FRAUD_ALERTS_TABLE", "fraud_alerts")

VALID_CURRENCIES = {"KES", "USD", "EUR"}
BLACKLISTED_MERCHANTS = {"MCH-UNKNOWN-OFFSHORE", "MCH-BLOCKED-999"}
HIGH_VALUE_THRESHOLD = Decimal("150000.00")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format."""
    return datetime.now(timezone.utc).isoformat()


def build_clients():
    """Initialize boto3 clients/resources targeting LocalStack (or real AWS if endpoint is empty)."""
    kwargs: Dict[str, Any] = {"region_name": AWS_REGION}
    if ENDPOINT_URL:
        kwargs["endpoint_url"] = ENDPOINT_URL

    s3 = boto3.client("s3", **kwargs)
    sqs = boto3.client("sqs", **kwargs)
    dynamodb = boto3.resource("dynamodb", **kwargs)
    return s3, sqs, dynamodb


# =============================================================================
# Validation & Fraud Rules
# =============================================================================
def validate_transaction(txn: Dict[str, Any]) -> Tuple[bool, str | None]:
    """Check required fields, positive numeric amount, and allowed currency."""
    if not txn.get("transaction_id"):
        return False, "missing_transaction_id"
    if not txn.get("account_id"):
        return False, "missing_account_id"

    amount = txn.get("amount")
    if amount is None or not isinstance(amount, (int, float)) or amount <= 0:
        return False, "invalid_or_missing_amount"

    if txn.get("currency") not in VALID_CURRENCIES:
        return False, "invalid_currency"

    return True, None


def evaluate_fraud_rules(txn: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Return (is_flagged, list_of_triggered_rules)."""
    rules_triggered: List[str] = []
    amount = Decimal(str(txn["amount"]))

    if amount >= HIGH_VALUE_THRESHOLD:
        rules_triggered.append("HIGH_VALUE_TRANSACTION")
    if txn.get("merchant_id") in BLACKLISTED_MERCHANTS:
        rules_triggered.append("BLACKLISTED_MERCHANT")

    return len(rules_triggered) > 0, rules_triggered


# =============================================================================
# DynamoDB Helpers (Why DynamoDB? O(1) lookup by transaction_id + flexible schema)
# =============================================================================
def record_status_if_new(status_table, txn_id: str, item: Dict[str, Any]) -> bool:
    """
    Atomically write a transaction status ONLY if `transaction_id` does not exist yet.
    Returns True if this is the first time we see it, False if it is a duplicate.
    """
    try:
        status_table.put_item(
            Item={"transaction_id": txn_id, **item},
            ConditionExpression="attribute_not_exists(transaction_id)",
        )
        return True
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "ConditionalCheckFailedException":
            return False
        raise


def write_fraud_alert(fraud_table, txn: Dict[str, Any], rules: List[str]) -> None:
    """Insert a flagged transaction into `fraud_alerts` (PK=account_id, SK=created_at)."""
    fraud_table.put_item(
        Item={
            "account_id": txn["account_id"],
            "created_at": utc_now_iso(),
            "transaction_id": txn["transaction_id"],
            "merchant_id": txn.get("merchant_id", "UNKNOWN"),
            "amount": Decimal(str(txn["amount"])),
            "currency": txn["currency"],
            "rules_triggered": rules,
            "risk_score": 90 if "BLACKLISTED_MERCHANT" in rules else 70,
        }
    )


# =============================================================================
# S3 Event Processing
# =============================================================================
def extract_s3_records(sqs_body: str) -> List[Tuple[str, str]]:
    """
    Unwrap the double-encoded SNS -> S3 JSON message from SQS Body.
    Returns a list of (bucket_name, object_key) tuples.
    """
    outer = json.loads(sqs_body)
    s3_event = json.loads(outer["Message"]) if "Message" in outer else outer

    results: List[Tuple[str, str]] = []
    for record in s3_event.get("Records", []):
        bucket = record["s3"]["bucket"]["name"]
        key = unquote_plus(record["s3"]["object"]["key"])
        results.append((bucket, key))
    return results


def process_s3_batch(s3, dynamodb, source_bucket: str, source_key: str) -> None:
    """Download one JSON batch from S3, process every transaction, and write outputs."""
    print(f"[INFO] Downloading s3://{source_bucket}/{source_key}")
    obj = s3.get_object(Bucket=source_bucket, Key=source_key)
    records = json.loads(obj["Body"].read().decode("utf-8"))

    if not isinstance(records, list):
        raise ValueError(f"Expected a JSON array in {source_key}, got {type(records).__name__}")

    status_table = dynamodb.Table(TXN_STATUS_TABLE)
    fraud_table = dynamodb.Table(FRAUD_ALERTS_TABLE)

    processed: List[Dict[str, Any]] = []
    quarantined: List[Dict[str, Any]] = []
    stats = {"processed": 0, "flagged": 0, "quarantined": 0, "duplicates": 0}

    for txn in records:
        is_valid, reason = validate_transaction(txn)
        if not is_valid:
            quarantined.append({"record": txn, "reason": reason, "source_file": source_key})
            stats["quarantined"] += 1
            continue

        txn_id = txn["transaction_id"]
        is_flagged, rules = evaluate_fraud_rules(txn)
        status_value = "FLAGGED" if is_flagged else "PROCESSED"

        is_new = record_status_if_new(
            status_table,
            txn_id=txn_id,
            item={
                "status": status_value,
                "account_id": txn["account_id"],
                "amount": Decimal(str(txn["amount"])),
                "currency": txn["currency"],
                "source_file": source_key,
                "processed_at": utc_now_iso(),
            },
        )

        if not is_new:
            stats["duplicates"] += 1
            print(f"[DUP] Skipping already-processed transaction_id={txn_id}")
            continue

        if is_flagged:
            write_fraud_alert(fraud_table, txn, rules)
            stats["flagged"] += 1
            print(f"[FRAUD] Flagged {txn_id} ({', '.join(rules)}) amount={txn['amount']} {txn['currency']}")

        processed.append({**txn, "status": status_value, "rules_triggered": rules})
        stats["processed"] += 1

    # Write clean & quarantined outputs to S3
    batch_name = os.path.basename(source_key)
    if processed:
        out_key = f"processed/{batch_name}"
        s3.put_object(
            Bucket=PROCESSED_BUCKET,
            Key=out_key,
            Body=json.dumps(processed, indent=2).encode("utf-8"),
            ContentType="application/json",
        )
        print(f"[OK] Wrote {len(processed)} records to s3://{PROCESSED_BUCKET}/{out_key}")

    if quarantined:
        q_key = f"quarantine/{batch_name}"
        s3.put_object(
            Bucket=QUARANTINE_BUCKET,
            Key=q_key,
            Body=json.dumps(quarantined, indent=2).encode("utf-8"),
            ContentType="application/json",
        )
        print(f"[WARN] Wrote {len(quarantined)} bad records to s3://{QUARANTINE_BUCKET}/{q_key}")

    print(f"[SUMMARY] {source_key} -> {json.dumps(stats)}")


# =============================================================================
# Main Polling Loop
# =============================================================================
def run_worker() -> None:
    s3, sqs, dynamodb = build_clients()
    print(f"[START] Worker listening on SQS: {QUEUE_URL}")
    print(f"[START] Endpoint: {ENDPOINT_URL} | Processed: {PROCESSED_BUCKET} | Quarantine: {QUARANTINE_BUCKET}")

    while True:
        try:
            response = sqs.receive_message(
                QueueUrl=QUEUE_URL,
                MaxNumberOfMessages=1,
                WaitTimeSeconds=5,
            )
            messages = response.get("Messages", [])
            if not messages:
                continue

            for msg in messages:
                receipt_handle = msg["ReceiptHandle"]
                for bucket, key in extract_s3_records(msg["Body"]):
                    process_s3_batch(s3, dynamodb, bucket, key)

                # Acknowledge message ONLY after processing succeeds
                sqs.delete_message(QueueUrl=QUEUE_URL, ReceiptHandle=receipt_handle)
                print(f"[ACK] Deleted SQS MessageId={msg['MessageId']}")

        except KeyboardInterrupt:
            print("\n[STOP] Worker shutting down cleanly.")
            sys.exit(0)
        except Exception as exc:
            # Message is NOT deleted, so SQS will retry and eventually route to DLQ
            print(f"[ERROR] Failed processing message (will retry / DLQ): {exc}", file=sys.stderr)
            time.sleep(2)


if __name__ == "__main__":
    run_worker()
