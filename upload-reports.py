import requests
import os
import sys
from datetime import datetime

DEFECTDOJO_URL = os.getenv("DEFECTDOJO_URL")
DEFECTDOJO_TOKEN = os.getenv("DEFECTDOJO_TOKEN")
REPOSITORY_NAME = os.getenv("REPOSITORY_NAME", "unknown-repo")
IMAGE_TAG = os.getenv("IMAGE_TAG", "")
BRANCH_NAME = os.getenv("BRANCH_NAME", "")
BUILD_ID = os.getenv("BUILD_ID", "")

SCAN_CONFIGS = {
    "semgrep": {
        "scan_type": "Semgrep JSON Report",
        "report_file": os.getenv("REPORT_FILE", "reports/semgrep-report.json"),
        "engagement": 1,
    },
    "trivy": {
        "scan_type": "Trivy Scan",
        "report_file": os.getenv("REPORT_FILE", "trivy-report.json"),
        "engagement": 2,
    },
}


def upload(scanner: str):
    config = SCAN_CONFIGS.get(scanner)
    if not config:
        print(f"Unknown scanner: '{scanner}'. Choose from: {list(SCAN_CONFIGS.keys())}")
        sys.exit(1)

    report_file = config["report_file"]
    if not os.path.exists(report_file):
        print(f"ERROR: Report file not found: {report_file}")
        sys.exit(1)

    file_size = os.path.getsize(report_file)
    print(f"Report file: {report_file} ({file_size} bytes)")

    if file_size == 0:
        print("ERROR: Report file is empty -- aborting upload")
        sys.exit(1)

    data = {
        "active": True,
        "verified": True,
        "scan_type": config["scan_type"],
        "minimum_severity": "Low",
        "engagement": config["engagement"],
        "scan_date": datetime.now().strftime("%Y-%m-%d"),
        "test_title": f"{scanner.capitalize()} Scan - {REPOSITORY_NAME}",
        "tags": REPOSITORY_NAME,
    }

    if IMAGE_TAG:
        data["version"] = IMAGE_TAG
        data["commit_hash"] = IMAGE_TAG
    if BRANCH_NAME:
        data["branch_tag"] = BRANCH_NAME
    if BUILD_ID:
        data["build_id"] = BUILD_ID

    print(f"Uploading to engagement {config['engagement']} as '{config['scan_type']}'...")

    response = requests.post(
        f"{DEFECTDOJO_URL}/api/v2/import-scan/",
        headers={"Authorization": f"Token {DEFECTDOJO_TOKEN}"},
        data=data,
        files={"file": open(report_file, "rb")},
    )

    print(f"Response status: {response.status_code}")
    try:
        print(f"Response body: {response.json()}")
    except Exception:
        print(f"Response body (raw): {response.text[:500]}")

    if response.status_code in [200, 201]:
        print(f"{scanner.capitalize()} report uploaded successfully for {REPOSITORY_NAME}")
    else:
        print(f"Upload failed for {scanner}: {response.status_code}")
        sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: python3 upload-reports.py <scanner>")
        print(f"  Scanners: {list(SCAN_CONFIGS.keys())}")
        sys.exit(1)

    upload(sys.argv[1])
