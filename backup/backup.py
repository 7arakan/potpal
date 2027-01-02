import gzip
import os
import subprocess
import time
from datetime import datetime, timedelta, timezone

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

DB_HOST = os.getenv("POSTGRES_HOST", "db")
DB_NAME = os.getenv("POSTGRES_DB", "plant")
DB_USER = os.getenv("POSTGRES_USER", "plant")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")

S3_ENDPOINT = os.getenv("S3_ENDPOINT", "http://rustfs:9000")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "")
BACKUP_BUCKET = os.getenv("BACKUP_BUCKET", "plant-backups")
RETENTION_DAYS = int(os.getenv("RETENTION_DAYS", "7"))
INTERVAL_HOURS = int(os.getenv("INTERVAL_HOURS", "24"))


def get_s3():
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def ensure_bucket(s3):
    for attempt in range(20):
        try:
            s3.head_bucket(Bucket=BACKUP_BUCKET)
            return
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchBucket", "NotFound"):
                s3.create_bucket(Bucket=BACKUP_BUCKET)
                print(f"[backup] created bucket: {BACKUP_BUCKET}")
                return
            time.sleep(2)
        except Exception as exc:
            print(f"[backup] waiting for RustFS ({attempt + 1}/20): {exc}")
            time.sleep(2)
    raise RuntimeError("Could not reach RustFS")


def take_backup(s3):
    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD

    # 1. Dump the whole database as plain SQL text
    res = subprocess.run(
        ["pg_dump", "-h", DB_HOST, "-U", DB_USER, "-d", DB_NAME, "--no-owner", "--no-acl"],
        env=env,
        capture_output=True,
        check=True,
    )
    # 2. Compress with gzip
    compressed = gzip.compress(res.stdout)
    if len(compressed) < 100:
        raise RuntimeError(f"Backup looks too small ({len(compressed)} bytes)!")

    # 3. Upload to S3 bucket with timestamped name
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d_%H-%M-%S")
    key = f"db/potpal_{stamp}.sql.gz"
    s3.put_object(Bucket=BACKUP_BUCKET, Key=key, Body=compressed, ContentType="application/gzip")
    print(f"[backup] uploaded {key} ({len(compressed)} bytes, raw {len(res.stdout)} bytes)")


def cleanup_old(s3):
    cutoff = datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)
    resp = s3.list_objects_v2(Bucket=BACKUP_BUCKET, Prefix="db/")
    deleted = 0
    for obj in resp.get("Contents", []):
        if obj["LastModified"] < cutoff:
            s3.delete_object(Bucket=BACKUP_BUCKET, Key=obj["Key"])
            print(f"[backup] deleted old backup: {obj['Key']}")
            deleted += 1
    if deleted == 0:
        print(f"[backup] retention check ok (keeping last {RETENTION_DAYS}d)")


def main():
    s3 = get_s3()
    ensure_bucket(s3)
    while True:
        try:
            take_backup(s3)
            cleanup_old(s3)
        except Exception as exc:
            print(f"[backup] ERROR: {exc}")
        time.sleep(INTERVAL_HOURS * 3600)


if __name__ == "__main__":
    main()
