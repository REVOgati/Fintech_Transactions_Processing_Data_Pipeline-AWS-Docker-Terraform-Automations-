"""
Local FinTech Transaction Batch Generator (Producer)
----------------------------------------------------
Generates a realistic batch of mobile-money / payment transactions containing:
  1. Valid transactions (normal amounts, valid currencies & merchants)
  2. Duplicate transactions (reused transaction_id to test idempotency)
  3. Malformed transactions (missing/invalid fields to test quarantine & DLQ)
  4. High-value / suspicious transactions (to test fraud-alert rules)

Usage (inside your activated Python venv):
    python src/producer/generate_transactions.py
    python src/producer/generate_transactions.py --count 50 --output sample_batch.json
"""

import argparse
import json
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List


# Sample reference data for realistic mobile-money / FinTech simulation
CURRENCIES = ["KES", "USD", "EUR"]
MERCHANTS = [
    "MCH-NAIROBI-GROCERY",
    "MCH-KPLC-UTILITY",
    "MCH-TRANSIT-PAY",
    "MCH-ONLINE-RETAIL",
    "MCH-PHARMACY-PLUS",
]
BLACKLISTED_MERCHANTS = ["MCH-UNKNOWN-OFFSHORE", "MCH-BLOCKED-999"]
PAYMENT_CHANNELS = ["MPESA", "CARD", "BANK_TRANSFER"]


def make_timestamp(max_minutes_ago: int = 120) -> str:
    """Return an ISO-8601 UTC timestamp within the last `max_minutes_ago` minutes."""
    offset = timedelta(minutes=random.randint(0, max_minutes_ago))
    return (datetime.now(timezone.utc) - offset).isoformat()


def create_valid_transaction() -> Dict[str, Any]:
    """Build a single clean, schema-compliant transaction record."""
    return {
        "transaction_id": f"TXN-{uuid.uuid4().hex[:12].upper()}",
        "account_id": f"ACC-{random.randint(1000, 1025)}",
        "merchant_id": random.choice(MERCHANTS),
        "amount": round(random.uniform(50.0, 15000.0), 2),
        "currency": random.choice(CURRENCIES),
        "channel": random.choice(PAYMENT_CHANNELS),
        "timestamp": make_timestamp(),
    }


def create_suspicious_transaction() -> Dict[str, Any]:
    """Build a high-value or blacklisted-merchant transaction to trigger fraud rules."""
    txn = create_valid_transaction()
    if random.random() < 0.6:
        # High-value spike above typical threshold
        txn["amount"] = round(random.uniform(150000.0, 500000.0), 2)
    else:
        # Known risky merchant
        txn["merchant_id"] = random.choice(BLACKLISTED_MERCHANTS)
        txn["amount"] = round(random.uniform(25000.0, 95000.0), 2)
    return txn


def create_malformed_transaction() -> Dict[str, Any]:
    """Build an intentionally broken payload to test validation & quarantine handling."""
    defect = random.choice(["missing_amount", "negative_amount", "invalid_currency", "missing_account"])
    txn = create_valid_transaction()

    if defect == "missing_amount":
        txn.pop("amount", None)
    elif defect == "negative_amount":
        txn["amount"] = -round(random.uniform(10.0, 500.0), 2)
    elif defect == "invalid_currency":
        txn["currency"] = "INVALID_CCY"
    elif defect == "missing_account":
        txn.pop("account_id", None)

    return txn


def generate_batch(total_count: int, seed: int | None = None) -> List[Dict[str, Any]]:
    """
    Generate a mixed batch of transactions:
      - ~70% valid
      - ~10% suspicious (fraud candidates)
      - ~10% malformed (quarantine candidates)
      - ~10% exact duplicates (idempotency candidates)
    """
    if total_count <= 0:
        raise ValueError("total_count must be a positive integer.")

    if seed is not None:
        random.seed(seed)

    batch: List[Dict[str, Any]] = []
    valid_pool: List[Dict[str, Any]] = []

    for _ in range(total_count):
        roll = random.random()
        if roll < 0.70:
            txn = create_valid_transaction()
            valid_pool.append(txn)
            batch.append(txn)
        elif roll < 0.80:
            batch.append(create_suspicious_transaction())
        elif roll < 0.90:
            batch.append(create_malformed_transaction())
        else:
            # Reuse a previous valid transaction if available; otherwise create a new valid one
            if valid_pool:
                duplicate = dict(random.choice(valid_pool))
                batch.append(duplicate)
            else:
                txn = create_valid_transaction()
                valid_pool.append(txn)
                batch.append(txn)

    random.shuffle(batch)
    return batch


def write_batch_to_file(batch: List[Dict[str, Any]], output_path: Path) -> None:
    """Write the generated batch as pretty-printed JSON, creating parent folders if needed."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(batch, fh, indent=2)


def summarize_batch(batch: List[Dict[str, Any]]) -> Dict[str, int]:
    """Compute a quick summary so you can verify edge cases were included."""
    seen_ids = set()
    duplicates = 0
    malformed = 0
    high_value = 0

    for txn in batch:
        tid = txn.get("transaction_id")
        if tid in seen_ids:
            duplicates += 1
        elif tid:
            seen_ids.add(tid)

        amount = txn.get("amount")
        currency = txn.get("currency")
        account_id = txn.get("account_id")

        if (
            amount is None
            or not isinstance(amount, (int, float))
            or amount <= 0
            or currency not in CURRENCIES
            or not account_id
        ):
            malformed += 1
        elif amount >= 150000.0 or txn.get("merchant_id") in BLACKLISTED_MERCHANTS:
            high_value += 1

    return {
        "total_records": len(batch),
        "duplicates": duplicates,
        "malformed": malformed,
        "suspicious_candidates": high_value,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate local FinTech test transactions.")
    parser.add_argument("--count", type=int, default=25, help="Number of transactions to generate (default: 25).")
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/sample_batch_two.json"),
        help="Output JSON file path (default: data/sample_batch.json).",
    )
    parser.add_argument("--seed", type=int, default=None, help="Optional random seed for reproducible output.")
    args = parser.parse_args()

    try:
        batch = generate_batch(total_count=args.count, seed=args.seed)
        write_batch_to_file(batch, args.output)
        stats = summarize_batch(batch)
    except Exception as exc:
        print(f"[ERROR] Failed to generate transaction batch: {exc}", file=sys.stderr)
        return 1

    print(f"[OK] Wrote {stats['total_records']} records to {args.output}")
    print(json.dumps(stats, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
