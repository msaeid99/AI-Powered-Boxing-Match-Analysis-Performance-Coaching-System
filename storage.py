"""Video storage (SeaweedFS, which speaks the same language as Amazon S3)."""

import boto3
from botocore.config import Config

import config


def make_client(access_key: str, secret_key: str):
    return boto3.client(
        "s3",
        endpoint_url=config.S3_ENDPOINT_URL,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",  # required by the protocol, not a real place
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=10,
            retries={"max_attempts": 2},
        ),
    )


client = make_client(config.S3_ACCESS_KEY, config.S3_SECRET_KEY)


def check() -> None:
    """Raises an error if the bucket cannot be reached."""
    client.list_objects_v2(Bucket=config.S3_BUCKET, MaxKeys=1)
