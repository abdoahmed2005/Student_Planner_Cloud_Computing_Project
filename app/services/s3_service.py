"""Private Amazon S3 storage operations.

boto3 uses the default AWS credential chain. On EC2 this resolves to the
instance profile (LabRole); no access keys are ever stored in the application.
"""

from __future__ import annotations

from uuid import uuid4

import boto3
from botocore.exceptions import BotoCoreError, ClientError
from flask import current_app

from app.services.validation import file_extension, safe_filename


class StorageError(RuntimeError):
    """Raised when the storage provider cannot complete an operation."""


def _bucket() -> str:
    bucket = (current_app.config.get("S3_BUCKET_NAME") or "").strip()
    if not bucket:
        raise StorageError(
            "Cloud storage is not configured. Set S3_BUCKET_NAME in the environment."
        )
    return bucket


def _client():
    return boto3.client(
        "s3", region_name=current_app.config.get("AWS_REGION", "us-east-1")
    )


def build_key(user_id: int, course_id: int, filename: str) -> str:
    extension = file_extension(filename)
    return (
        f"materials/user-{user_id}/course-{course_id}/"
        f"{uuid4().hex}{extension}"
    )


def upload_file(file_obj, key: str, content_type: str) -> None:
    try:
        _client().upload_fileobj(
            file_obj,
            _bucket(),
            key,
            ExtraArgs={"ContentType": content_type},
        )
    except (BotoCoreError, ClientError) as exc:
        current_app.logger.exception("S3 upload failed for key %s", key)
        raise StorageError(
            "The file could not be uploaded to cloud storage. Please try again."
        ) from exc


def generate_download_url(key: str, filename: str) -> str:
    header_name = safe_filename(filename) or "download"
    try:
        return _client().generate_presigned_url(
            "get_object",
            Params={
                "Bucket": _bucket(),
                "Key": key,
                "ResponseContentDisposition": (
                    f'attachment; filename="{header_name}"'
                ),
            },
            ExpiresIn=int(current_app.config.get("S3_PRESIGN_EXPIRY", 300)),
        )
    except (BotoCoreError, ClientError) as exc:
        current_app.logger.exception("S3 presign failed for key %s", key)
        raise StorageError(
            "The download link could not be created. Please try again."
        ) from exc


def delete_object(key: str) -> bool:
    try:
        _client().delete_object(Bucket=_bucket(), Key=key)
        return True
    except (StorageError, BotoCoreError, ClientError):
        current_app.logger.exception("S3 delete failed for key %s", key)
        return False


def delete_objects(keys: list[str]) -> bool:
    if not keys:
        return True
    success = True
    for start in range(0, len(keys), 1000):
        batch = [
            {"Key": key} for key in keys[start : start + 1000] if key
        ]
        if not batch:
            continue
        try:
            _client().delete_objects(
                Bucket=_bucket(), Delete={"Objects": batch}
            )
        except (StorageError, BotoCoreError, ClientError):
            current_app.logger.exception(
                "S3 batch delete failed for %s keys", len(batch)
            )
            success = False
    return success
