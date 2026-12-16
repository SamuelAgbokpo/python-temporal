import json
import logging
import os
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import shutil

from google.cloud import storage
from pymongo import MongoClient, ASCENDING
from temporalio import activity
from dotenv import load_dotenv

from common.imisi_training_data_helpers import (
    MESSAGES_COLLECTION,
    USER_PROFILES_COLLECTION,
    BENEFICIARIES_COLLECTION,
    TRANSACTION_RECORDS_COLLECTION,
    hash_sender_id,
    strip_phone_numbers,
    strip_mongo_id,
    build_transaction_outcomes,
    extract_intent_samples,
    extract_entity_samples,
    extract_dialogue_turns,
    extract_recommendation_features,
    get_user_text,
    JsonlWriter,
)

load_dotenv()
logger = logging.getLogger(__name__)

_mongo_client: Optional[MongoClient] = None


def _get_db():
    global _mongo_client
    conn_str = os.getenv("CONNECTION_STRING")
    db_name = os.getenv("DB_NAME", "bill_vending")
    if not conn_str:
        raise ValueError("CONNECTION_STRING environment variable is not set")
    if not _mongo_client:
        _mongo_client = MongoClient(conn_str)
    return _mongo_client[db_name]


def _build_date_filter(since: Optional[str], until: Optional[str]) -> Optional[Dict]:
    if not since and not until:
        return None
    date_filter = {}
    if since:
        date_filter["$gte"] = datetime.strptime(since, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    if until:
        date_filter["$lte"] = datetime.strptime(until, "%Y-%m-%d").replace(tzinfo=timezone.utc)
    return date_filter


@activity.defn(name="imisi_fetch_distinct_senders")
def fetch_distinct_senders(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Fetch distinct sender IDs from MongoDB that have bot responses.

    Returns dict with 'senders' (list of sender_id strings) and 'total' count.
    """
    db = _get_db()
    date_filter = _build_date_filter(params.get("since"), params.get("until"))

    query = {"bot_response": {"$exists": True}}
    if date_filter:
        query["created_at"] = date_filter

    senders = db[MESSAGES_COLLECTION].distinct("sender_id", query)
    logger.info(f"Found {len(senders)} distinct senders with bot responses")

    return {"senders": senders, "total": len(senders)}


@activity.defn(name="imisi_extract_training_data_batch")
def extract_training_data_batch(
    sender_ids: List[str], params: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Process a batch of sender IDs and write extraction results to JSONL files.

    Returns batch-level stats (counts per output type, skipped, errors).
    """
    db = _get_db()
    date_filter = _build_date_filter(params.get("since"), params.get("until"))
    anonymize = params.get("anonymize_pii", True)
    output_dir = params.get("output_dir", "./training_data_export")

    os.makedirs(output_dir, exist_ok=True)

    stats = {
        "users_processed": 0,
        "users_with_data": 0,
        "users_skipped_empty": 0,
        "users_skipped_error": 0,
        "intent_samples": 0,
        "entity_samples": 0,
        "dialogue_turns": 0,
        "recommendation_records": 0,
        "raw_conversations": 0,
        "intent_distribution": {},
        "outcome_distribution": {},
        "entity_present_counts": {},
        "entity_total_counts": {},
        "errors": [],
    }

    intent_w = JsonlWriter(os.path.join(output_dir, "intent_classification.jsonl"))
    intent_w.file.close()
    intent_w.file = open(intent_w.filepath, "a", encoding="utf-8")

    entity_w = JsonlWriter(os.path.join(output_dir, "entity_extraction.jsonl"))
    entity_w.file.close()
    entity_w.file = open(entity_w.filepath, "a", encoding="utf-8")

    dialogue_w = JsonlWriter(os.path.join(output_dir, "dialogue_turns.jsonl"))
    dialogue_w.file.close()
    dialogue_w.file = open(dialogue_w.filepath, "a", encoding="utf-8")

    rec_w = JsonlWriter(os.path.join(output_dir, "recommendation_features.jsonl"))
    rec_w.file.close()
    rec_w.file = open(rec_w.filepath, "a", encoding="utf-8")

    raw_w = JsonlWriter(os.path.join(output_dir, "raw_conversations.jsonl"))
    raw_w.file.close()
    raw_w.file = open(raw_w.filepath, "a", encoding="utf-8")

    for sender_id in sender_ids:
        stats["users_processed"] += 1
        sender_hash = hash_sender_id(sender_id)

        try:
            query = {"sender_id": sender_id, "bot_response": {"$exists": True}}
            if date_filter:
                query["created_at"] = date_filter
            messages = list(
                db[MESSAGES_COLLECTION].find(query).sort("created_at", ASCENDING)
            )
        except Exception as e:
            stats["users_skipped_error"] += 1
            stats["errors"].append(f"{sender_hash}: {e}")
            logger.warning("Error fetching messages for %s: %s", sender_hash, e)
            continue

        if not messages:
            stats["users_skipped_empty"] += 1
            continue

        stats["users_with_data"] += 1

        profile = db[USER_PROFILES_COLLECTION].find_one({"sender_id": sender_id})
        beneficiaries = list(db[BENEFICIARIES_COLLECTION].find({"sender_id": sender_id}))
        transactions = list(
            db[TRANSACTION_RECORDS_COLLECTION]
            .find({"sender_id": sender_id})
            .sort("recorded_at", ASCENDING)
        )
        transaction_outcomes = build_transaction_outcomes(transactions)

        # Intent classification
        intent_samples = extract_intent_samples(
            messages, sender_hash, anonymize, transaction_outcomes
        )
        for sample in intent_samples:
            intent_w.write(sample)
            label = sample.get("label", "unknown")
            stats["intent_distribution"][label] = stats["intent_distribution"].get(label, 0) + 1
            outcome = sample.get("outcome", "unknown")
            stats["outcome_distribution"][outcome] = stats["outcome_distribution"].get(outcome, 0) + 1
        stats["intent_samples"] += len(intent_samples)

        # Entity extraction
        entity_samples = extract_entity_samples(messages, sender_hash, anonymize)
        for sample in entity_samples:
            entity_w.write(sample)
            for e in sample.get("required_entities", []):
                stats["entity_total_counts"][e] = stats["entity_total_counts"].get(e, 0) + 1
                if e not in sample.get("missing_entities", []):
                    stats["entity_present_counts"][e] = stats["entity_present_counts"].get(e, 0) + 1
        stats["entity_samples"] += len(entity_samples)

        # Dialogue turns
        dialogue_samples = extract_dialogue_turns(
            messages, sender_hash, anonymize, transaction_outcomes
        )
        for sample in dialogue_samples:
            dialogue_w.write(sample)
        stats["dialogue_turns"] += len(dialogue_samples)

        # Recommendation features
        rec_features = extract_recommendation_features(
            profile, beneficiaries, transactions, messages, sender_hash
        )
        if rec_features:
            rec_w.write(rec_features)
            stats["recommendation_records"] += 1

        # Raw conversation backup
        raw_record = {
            "sender_id_hash": sender_hash,
            "messages": [
                {
                    "user_text": get_user_text(m),
                    "bot_response": strip_mongo_id(m.get("bot_response") or {}),
                    "created_at": m.get("created_at"),
                }
                for m in messages
            ],
        }
        if profile:
            raw_record["profile"] = strip_mongo_id(profile)
        if beneficiaries:
            raw_record["beneficiaries"] = [strip_mongo_id(b) for b in beneficiaries]
        if anonymize:
            raw_record = json.loads(
                strip_phone_numbers(
                    json.dumps(raw_record, ensure_ascii=False, default=str)
                )
            )
        raw_w.write(raw_record)
        stats["raw_conversations"] += 1

    # Close all writers
    intent_w.close()
    entity_w.close()
    dialogue_w.close()
    rec_w.close()
    raw_w.close()

    logger.info(
        "Batch complete: %d users processed, %d with data, %d intent, %d entity, %d dialogue samples",
        stats["users_processed"],
        stats["users_with_data"],
        stats["intent_samples"],
        stats["entity_samples"],
        stats["dialogue_turns"],
    )

    return stats


@activity.defn(name="imisi_write_extraction_summary")
def write_extraction_summary(
    aggregated_stats: Dict[str, Any], params: Dict[str, Any]
) -> Dict[str, Any]:
    """
    Write a final extraction_summary.json from aggregated batch stats.

    Returns the summary dict.
    """
    output_dir = params.get("output_dir", "./training_data_export")

    # Compute entity coverage ratios
    entity_coverage = {}
    entity_total = aggregated_stats.get("entity_total_counts", {})
    entity_present = aggregated_stats.get("entity_present_counts", {})
    for e, total in entity_total.items():
        present = entity_present.get(e, 0)
        entity_coverage[e] = round(present / total, 3) if total > 0 else 0.0

    summary = {
        "extraction_timestamp": datetime.now(timezone.utc).isoformat(),
        "source": "mongodb",
        "date_filter": {"since": params.get("since"), "until": params.get("until")},
        "duration_seconds": aggregated_stats.get("duration_seconds", 0),
        "total_users_scanned": aggregated_stats.get("users_processed", 0),
        "total_users_with_data": aggregated_stats.get("users_with_data", 0),
        "total_users_skipped_empty": aggregated_stats.get("users_skipped_empty", 0),
        "total_users_skipped_error": aggregated_stats.get("users_skipped_error", 0),
        "total_intent_samples": aggregated_stats.get("intent_samples", 0),
        "total_entity_samples": aggregated_stats.get("entity_samples", 0),
        "total_dialogue_turns": aggregated_stats.get("dialogue_turns", 0),
        "total_recommendation_records": aggregated_stats.get("recommendation_records", 0),
        "total_raw_conversations": aggregated_stats.get("raw_conversations", 0),
        "intent_distribution": dict(
            sorted(
                aggregated_stats.get("intent_distribution", {}).items(),
                key=lambda x: -x[1],
            )
        ),
        "entity_coverage": entity_coverage,
        "outcome_distribution": aggregated_stats.get("outcome_distribution", {}),
    }

    summary_path = os.path.join(output_dir, "extraction_summary.json")
    with open(summary_path, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=2, ensure_ascii=False, default=str)

    logger.info("Extraction summary written to %s", summary_path)
    return summary

@activity.defn(name="imisi_upload_training_data_to_gcs")
def upload_training_data_to_gcs(params: Dict[str, Any]) -> Dict[str, Any]:
    """
    Upload all extracted training data files from the local output directory
    to Google Cloud Storage, then clean up local files.
    """
    output_dir = params.get("output_dir", "./training_data_export")
    gcs_bucket_name = os.getenv("GCS_BUCKET", "femi-data-bucket")
    if not gcs_bucket_name:
        raise ValueError("GCS_BUCKET environment variable is not set")

    gcs_prefix = os.getenv("IMISI_TRAINING_DATA_GCS_PREFIX", "imisi-training-data/")
    timestamp_folder = os.path.basename(output_dir.rstrip("/"))
    gcs_base_path = f"{gcs_prefix}{timestamp_folder}"

    storage_client = storage.Client()
    bucket = storage_client.bucket(gcs_bucket_name)

    gcs_uris = []
    uploaded_count = 0

    for filename in os.listdir(output_dir):
        filepath = os.path.join(output_dir, filename)
        if not os.path.isfile(filepath):
            continue

        blob_name = f"{gcs_base_path}/{filename}"
        blob = bucket.blob(blob_name)
        blob.upload_from_filename(filepath)

        gcs_uri = f"gs://{gcs_bucket_name}/{blob_name}"
        gcs_uris.append(gcs_uri)
        uploaded_count += 1
        logger.info("Uploaded %s -> %s", filename, gcs_uri)

    shutil.rmtree(output_dir, ignore_errors=True)
    logger.info(
        "Uploaded %d files to GCS and cleaned up local directory %s",
        uploaded_count, output_dir,
    )

    return {
        "gcs_uris": gcs_uris,
        "gcs_prefix": f"gs://{gcs_bucket_name}/{gcs_base_path}/",
        "files_uploaded": uploaded_count,
    }
