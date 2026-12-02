"""Small synchronous S3 helpers shared by backend services."""

def upload_bytes(bucket: str, key: str, body: bytes, content_type: str, region: str) -> None:
    import boto3

    boto3.client("s3", region_name=region).put_object(
        Bucket=bucket, Key=key, Body=body, ContentType=content_type,
        ServerSideEncryption="AES256",
    )


def download_bytes(bucket: str, key: str, region: str) -> bytes:
    import boto3

    response = boto3.client("s3", region_name=region).get_object(Bucket=bucket, Key=key)
    return response["Body"].read()


def delete_object(bucket: str, key: str, region: str) -> None:
    import boto3

    boto3.client("s3", region_name=region).delete_object(Bucket=bucket, Key=key)
