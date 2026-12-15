"""Shared dev contract between admission, the miner and the credit ledger."""

import os
from datetime import UTC, datetime

from google.cloud import firestore

TERMS = "shared-results-v1"
TIERS = ((50, 1), (100, 2), (150, 3), (185, 5))
SUBMISSIONS = "submissions_dev"  # DENV
ACCOUNTS = "alpha_dev_accounts"  # DENV
DATASETS = "alpha_dev_datasets"  # DENV
TOKENS = "alpha_dev_tokens"  # DENV
ORDERS = "alpha_dev_orders"  # DENV


def enabled():
    return os.getenv("SPILE_ALPHA") == "dev"  # DENV


def price(width):
    if 2 <= width <= 185:
        return next(cost for maximum, cost in TIERS if width <= maximum)
    raise ValueError("Mining requires 2 to 185 numeric columns")


def finish(db, uid, success, count=0):
    """Consume a reservation or restore it once, even on duplicate callbacks."""
    ref = db.collection(SUBMISSIONS).document(uid)

    @firestore.transactional
    def settle(tx):
        row = ref.get(transaction=tx).to_dict()
        if not row or row.get("billing") != "held":
            return
        dataset = db.collection(DATASETS).document(row["dataset"])
        account = db.collection(ACCOUNTS).document(row["owner"])
        tx.update(
            account,
            {
                "pending": firestore.ArrayRemove([uid]),
                "balance": firestore.Increment(0 if success else row["credits"]),
            },
        )
        if success:
            tx.set(dataset, {"run": row["run"], "findings": count, "state": "done"})
        else:
            tx.delete(dataset)
        tx.update(
            ref,
            {
                "billing": "charged" if success else "released",
                "status": "complete" if success else "failed",
                "findings_count": count,
                "updated_at": datetime.now(UTC),
            },
        )

    settle(db.transaction())


def reservation(db, uid):
    row = db.collection(SUBMISSIONS).document(uid).get().to_dict()
    if not row or row.get("terms") != TERMS or row.get("billing") != "held":
        raise ValueError("Missing shared mining reservation")
    return row


def check_width(width):
    row = reservation(firestore.Client(), os.environ["SUBMISSION_ID"])
    if price(width) > row["credits"]:
        raise ValueError("Cleaned table exceeds approved tier. Request a new quote.")


def complete(record):
    """Only a successful, consented mine can enter the isolated dev index."""
    from pans import index

    db = firestore.Client()
    uid = os.environ["SUBMISSION_ID"]
    if record.get("outcome") != "succeeded":
        finish(db, uid, False)
        return
    row = reservation(db, uid)
    if record["source"] != row["table"] or not enabled():
        raise ValueError("Unexpected mining source")
    # The warehouse table name contains a private submission capability.
    source = "spile.shared." + row["run"]
    status = dict(
        record, public=True, source=source, written=None, indexed_at=datetime.now(UTC).isoformat()
    )
    records = [
        dict(item, source=source, finding_id=None, redundancy_group=None)
        for item in record["_finding_records"]
    ]
    run, findings = index.rows_for(row["run"], status, records)
    for item in findings:
        for side in ("left", "right"):
            item[side + "_text"] = translation(item[side + "_sql"])
    # Publish the run last so a failed findings load is never searchable.
    index.write([], findings)
    index.write([run], [])
    finish(db, uid, True, len(findings))


def translation(clause):
    """Render only the miner's predicate grammar, preserving boolean grouping."""
    from pans.identity import parse_sql

    def render(node):
        if hasattr(node, "parts"):
            return "(" + (" " + node.op.lower() + " ").join(map(render, node.parts)) + ")"
        value = node.lower if node.lower is not None else node.upper
        bound = "at least" if node.lower is not None else "at most"
        return f"{node.column} is {bound} {value}"

    return render(parse_sql(clause))
