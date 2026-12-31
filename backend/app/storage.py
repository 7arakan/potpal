import os
import time
from pathlib import Path

import boto3
from botocore.client import Config
from botocore.exceptions import ClientError

S3_ENDPOINT = os.getenv("S3_ENDPOINT", "http://rustfs:9000")
S3_BUCKET = os.getenv("S3_BUCKET", "plant-media")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "")


def get_s3():
    return boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def ensure_bucket(retries: int = 20):
    s3 = get_s3()
    for attempt in range(retries):
        try:
            s3.head_bucket(Bucket=S3_BUCKET)
            return
        except ClientError as exc:
            code = str(exc.response.get("Error", {}).get("Code", ""))
            if code in ("404", "NoSuchBucket", "NotFound"):
                s3.create_bucket(Bucket=S3_BUCKET)
                print(f"Created S3 bucket: {S3_BUCKET}")
                return
            if attempt == retries - 1:
                raise
            time.sleep(2)
        except Exception as exc:
            if attempt == retries - 1:
                raise
            print(f"Waiting for RustFS S3 ({attempt + 1}/{retries}): {exc}")
            time.sleep(2)


def upload_bytes(key: str, data: bytes, content_type: str):
    get_s3().put_object(Bucket=S3_BUCKET, Key=key, Body=data, ContentType=content_type)


def upload_file(key: str, path: Path, content_type: str):
    get_s3().upload_file(str(path), S3_BUCKET, key, ExtraArgs={"ContentType": content_type})


def download_file(key: str, dest: Path):
    get_s3().download_file(S3_BUCKET, key, str(dest))


def get_object(key: str, range_header: str | None = None):
    kwargs = {"Bucket": S3_BUCKET, "Key": key}
    if range_header:
        kwargs["Range"] = range_header
    return get_s3().get_object(**kwargs)


def object_exists(key: str) -> bool:
    try:
        get_s3().head_object(Bucket=S3_BUCKET, Key=key)
        return True
    except ClientError:
        return False


def delete_object(key: str):
    get_s3().delete_object(Bucket=S3_BUCKET, Key=key)
