"""CSV export generation and S3 upload."""

import csv
import io
import uuid
import boto3
from fastapi import HTTPException
from supabase import Client

from core.config import settings
from repositories.lead_repository import exportable_leads


def export_leads_csv_to_s3(
    db: Client,
    user_id: str,
    search: str = "",
    status: str = "all",
    min_score: int = 0,
) -> dict:
    """Generate a CSV from the user's leads and upload it to S3.

    Returns a dict with download_url, expires_in_seconds, and rows_exported.
    """
    bucket = settings.aws_s3_bucket
    region = settings.aws_region

    if not bucket:
        raise HTTPException(
            status_code=503,
            detail="AWS S3 export is not configured.",
        )

    # Use explicit credentials when configured; otherwise, boto3 falls back to its default credential chain.
    aws_credentials = {}

    if settings.aws_access_key_id and settings.aws_secret_access_key:
        aws_credentials = {
            "aws_access_key_id": settings.aws_access_key_id,
            "aws_secret_access_key": settings.aws_secret_access_key,
        }

    s3 = boto3.client(
        "s3",
        region_name=region,
        **aws_credentials,
    )

    # Use the authenticated user's Supabase client so RLS applies.
    leads = exportable_leads(
        db,
        search=search,
        lead_status=status,
        min_score=min_score,
    )

    fields = [
        "company_name",
        "domain",
        "website_url",
        "emails",
        "phones",
        "completeness_score",
        "status",
        "created_at",
    ]

    output = io.StringIO()
    writer = csv.DictWriter(output, fieldnames=fields)
    writer.writeheader()

    for lead in leads:
        row = dict(lead)
        for field in ("emails", "phones"):
            value = row.get(field) or []
            row[field] = "; ".join(map(str, value))
        writer.writerow(row)

    csv_bytes = output.getvalue().encode("utf-8-sig")
    object_key = f"exports/{user_id}/{uuid.uuid4()}.csv"

    try:
        s3.put_object(
            Bucket=bucket,
            Key=object_key,
            Body=csv_bytes,
            ContentType="text/csv; charset=utf-8",
            ServerSideEncryption="AES256",
        )

        # The link works temporarily; it does not make the S3 bucket public.
        download_url = s3.generate_presigned_url(
            "get_object",
            Params={
                "Bucket": bucket,
                "Key": object_key,
            },
            ExpiresIn=300,
        )
    except Exception as exc:
        # Log the underlying exception in server logs during debugging; don't expose credentials.
        raise HTTPException(
            status_code=502,
            detail="Could not create the S3 export.",
        ) from exc

    return {
        "download_url": download_url,
        "expires_in_seconds": 300,
        "rows_exported": len(leads),
    }
