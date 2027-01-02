import gzip
import os
import subprocess

import boto3
from botocore.client import Config

DB_HOST = os.getenv("POSTGRES_HOST", "db")
DB_USER = os.getenv("POSTGRES_USER", "plant")
DB_PASSWORD = os.getenv("POSTGRES_PASSWORD", "")
TEST_DB = "plant_restore_test"

S3_ENDPOINT = os.getenv("S3_ENDPOINT", "http://rustfs:9000")
S3_ACCESS_KEY = os.getenv("S3_ACCESS_KEY", "")
S3_SECRET_KEY = os.getenv("S3_SECRET_KEY", "")
BACKUP_BUCKET = os.getenv("BACKUP_BUCKET", "plant-backups")


def main():
    s3 = boto3.client(
        "s3",
        endpoint_url=S3_ENDPOINT,
        aws_access_key_id=S3_ACCESS_KEY,
        aws_secret_access_key=S3_SECRET_KEY,
        region_name="us-east-1",
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )

    objs = s3.list_objects_v2(Bucket=BACKUP_BUCKET, Prefix="db/").get("Contents", [])
    if not objs:
        raise RuntimeError("No backups found in S3!")
    latest = max(objs, key=lambda o: o["LastModified"])
    print(f"[restore-test] latest backup: {latest['Key']} ({latest['Size']} bytes)")

    gz_bytes = s3.get_object(Bucket=BACKUP_BUCKET, Key=latest["Key"])["Body"].read()
    sql_bytes = gzip.decompress(gz_bytes)
    print(f"[restore-test] decompressed SQL: {len(sql_bytes)} bytes")

    env = os.environ.copy()
    env["PGPASSWORD"] = DB_PASSWORD

    try:
        subprocess.run(
            ["psql", "-h", DB_HOST, "-U", DB_USER, "-d", "postgres", "-v", "ON_ERROR_STOP=1",
             "-c", f"DROP DATABASE IF EXISTS {TEST_DB};"],
            env=env, check=True, stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            ["psql", "-h", DB_HOST, "-U", DB_USER, "-d", "postgres", "-v", "ON_ERROR_STOP=1",
             "-c", f"CREATE DATABASE {TEST_DB};"],
            env=env, check=True, stdout=subprocess.DEVNULL,
        )
        subprocess.run(
            ["psql", "-h", DB_HOST, "-U", DB_USER, "-d", TEST_DB, "-v", "ON_ERROR_STOP=1"],
            input=sql_bytes, env=env, check=True, stdout=subprocess.DEVNULL,
        )
        out = subprocess.check_output(
            ["psql", "-h", DB_HOST, "-U", DB_USER, "-d", TEST_DB, "-c",
             "SELECT id, name, species, status, streak FROM plants ORDER BY id;"],
            env=env, text=True,
        )
        print("[restore-test] RESTORED PLANTS:\n" + out)
        print("[restore-test] SUCCESS! Backup is valid and restorable.")
    finally:
        subprocess.run(
            ["psql", "-h", DB_HOST, "-U", DB_USER, "-d", "postgres",
             "-c", f"DROP DATABASE IF EXISTS {TEST_DB};"],
            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )


if __name__ == "__main__":
    main()
