"""Creates the video bucket and lets the web app upload to it. Safe to run again.

    uv run python -m scripts.setup_storage
"""

import os

from botocore.exceptions import ClientError

import config
import storage


def main() -> None:
    secret = os.environ.get("S3_ADMIN_SECRET_KEY")
    if not secret:
        raise SystemExit("Run first: uv run python -m scripts.setup_env")
    admin = storage.make_client("bas-admin", secret)
    try:
        admin.create_bucket(Bucket=config.S3_BUCKET)
    except ClientError as exc:
        if exc.response["Error"]["Code"] not in (
            "BucketAlreadyExists",
            "BucketAlreadyOwnedByYou",
        ):
            raise
    # The browser uploads straight to storage, and must be able to read the ETag
    # of every uploaded part.
    admin.put_bucket_cors(
        Bucket=config.S3_BUCKET,
        CORSConfiguration={
            "CORSRules": [
                {
                    "AllowedOrigins": config.CORS_ORIGINS,
                    "AllowedMethods": ["GET", "HEAD", "PUT"],
                    "AllowedHeaders": ["*"],
                    "ExposeHeaders": ["ETag"],
                    "MaxAgeSeconds": 3600,
                }
            ]
        },
    )
    storage.check()  # the API's own key must be able to use the bucket
    print(f"Storage is ready: bucket {config.S3_BUCKET}")


if __name__ == "__main__":
    main()
