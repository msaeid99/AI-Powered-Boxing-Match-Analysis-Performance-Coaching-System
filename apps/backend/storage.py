"""Video storage (SeaweedFS, which speaks the same language as Amazon S3)."""

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

import config


def make_client(access_key: str, secret_key: str, endpoint_url: str | None = None):
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url or config.S3_ENDPOINT_URL,
        aws_access_key_id=access_key,
        aws_secret_access_key=secret_key,
        region_name="us-east-1",  # required by the protocol, not a real place
        config=Config(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            connect_timeout=3,
            read_timeout=10,
            retries={"max_attempts": 2},
            # Otherwise browsers would have to send an extra checksum header.
            request_checksum_calculation="when_required",
            response_checksum_validation="when_required",
        ),
    )


client = make_client(config.S3_ACCESS_KEY, config.S3_SECRET_KEY)
# Only signs links. A link works only for the address it was signed for.
public_client = make_client(
    config.S3_ACCESS_KEY, config.S3_SECRET_KEY, config.S3_PUBLIC_ENDPOINT_URL
)


def check() -> None:
    """Raises an error if the bucket cannot be reached."""
    client.list_objects_v2(Bucket=config.S3_BUCKET, MaxKeys=1)


def _is_missing(exc: ClientError) -> bool:
    return exc.response["Error"]["Code"] in ("NoSuchUpload", "NoSuchKey", "404")


def start_upload(key: str, content_type: str) -> str:
    answer = client.create_multipart_upload(
        Bucket=config.S3_BUCKET, Key=key, ContentType=content_type
    )
    return answer["UploadId"]


def sign_part(key: str, upload_id: str, part_number: int) -> str:
    return public_client.generate_presigned_url(
        "upload_part",
        Params={
            "Bucket": config.S3_BUCKET,
            "Key": key,
            "UploadId": upload_id,
            "PartNumber": part_number,
        },
        ExpiresIn=config.SIGNED_URL_SECONDS,
    )


def list_parts(key: str, upload_id: str) -> list[dict] | None:
    """The parts that arrived, or None if storage no longer has this upload."""
    pages = client.get_paginator("list_parts").paginate(
        Bucket=config.S3_BUCKET, Key=key, UploadId=upload_id
    )
    try:
        return [
            {
                "part_number": part["PartNumber"],
                "etag": part["ETag"].strip('"'),
                "size": part["Size"],
            }
            for page in pages
            for part in page.get("Parts", [])
        ]
    except ClientError as exc:
        if _is_missing(exc):
            return None
        raise


def finish_upload(key: str, upload_id: str, parts: list[dict]) -> None:
    client.complete_multipart_upload(
        Bucket=config.S3_BUCKET,
        Key=key,
        UploadId=upload_id,
        MultipartUpload={
            "Parts": [
                {"PartNumber": p["part_number"], "ETag": f'"{p["etag"]}"'}
                for p in parts
            ]
        },
    )


def cancel_upload(key: str, upload_id: str) -> None:
    try:
        client.abort_multipart_upload(
            Bucket=config.S3_BUCKET, Key=key, UploadId=upload_id
        )
    except ClientError as exc:
        if not _is_missing(exc):
            raise


def size_of(key: str) -> int | None:
    try:
        return client.head_object(Bucket=config.S3_BUCKET, Key=key)["ContentLength"]
    except ClientError as exc:
        if _is_missing(exc):
            return None
        raise


def read(key: str, first_bytes: int | None = None) -> bytes | None:
    extra = {"Range": f"bytes=0-{first_bytes - 1}"} if first_bytes else {}
    try:
        answer = client.get_object(Bucket=config.S3_BUCKET, Key=key, **extra)
        return answer["Body"].read()
    except ClientError as exc:
        if _is_missing(exc):
            return None
        raise


def write(key: str, data: bytes, content_type: str) -> None:
    client.put_object(
        Bucket=config.S3_BUCKET, Key=key, Body=data, ContentType=content_type
    )


def delete(key: str) -> None:
    client.delete_object(Bucket=config.S3_BUCKET, Key=key)


def count(prefix: str) -> int:
    """How many files have a name that starts with this (at most 1000)."""
    answer = client.list_objects_v2(Bucket=config.S3_BUCKET, Prefix=prefix)
    return answer["KeyCount"]


def delete_folder(prefix: str) -> None:
    """Deletes every file whose name starts with this."""
    pages = client.get_paginator("list_objects_v2").paginate(
        Bucket=config.S3_BUCKET, Prefix=prefix
    )
    for key in [item["Key"] for page in pages for item in page.get("Contents", [])]:
        delete(key)


def internal_link(key: str, seconds: int = 120) -> str:
    """A short-lived link for programs on this server, such as FFmpeg."""
    return client.generate_presigned_url(
        "get_object",
        Params={"Bucket": config.S3_BUCKET, "Key": key},
        ExpiresIn=seconds,
    )


def public_link(key: str, seconds: int, save_as: str | None = None) -> str:
    """A link the user's browser or phone can open. With save_as it downloads."""
    params = {"Bucket": config.S3_BUCKET, "Key": key}
    if save_as:
        params["ResponseContentDisposition"] = f'attachment; filename="{save_as}"'
    return public_client.generate_presigned_url(
        "get_object",
        Params=params,
        ExpiresIn=seconds,
    )
