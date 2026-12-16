from __future__ import annotations

import os
from dataclasses import dataclass

import boto3


@dataclass
class StorageService:
    bucket: str
    prefix: str = ""
    region: str = "us-east-1"

    @classmethod
    def from_env(cls) -> "StorageService | None":
        bucket = os.getenv("ACCOUNT_REPORT_S3_BUCKET") or os.getenv("WEEKLY_REPORT_S3_BUCKET")
        if not bucket:
            return None
        prefix = os.getenv("ACCOUNT_REPORT_S3_PREFIX", "account-reports/")
        region = os.getenv("AWS_REGION", "us-east-1")
        return cls(bucket=bucket, prefix=prefix, region=region)

    def upload_file(self, local_path: str) -> str:
        s3 = boto3.client("s3", region_name=self.region)
        filename = local_path.split("\\")[-1].split("/")[-1]
        clean_prefix = self.prefix.strip().strip("/")
        key = f"{clean_prefix}/{filename}" if clean_prefix else filename
        s3.upload_file(local_path, self.bucket, key)
        return f"s3://{self.bucket}/{key}"
