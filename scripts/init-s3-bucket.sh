#!/bin/sh
# Create the configured bucket if absent; fail on authentication/network errors.
set -eu

: "${S3_ENDPOINT:?S3_ENDPOINT is required}"
: "${S3_BUCKET:?S3_BUCKET is required}"

# The bucket name is interpolated into a JMESPath string literal below. Accept
# only S3 naming characters and length; reject quotes/control input before AWS.
case "$S3_BUCKET" in
    *[!abcdefghijklmnopqrstuvwxyz0123456789.-]*|[-.]*|*[-.]|*..*)
        echo "Invalid S3 bucket name" >&2
        exit 1
        ;;
esac
if [ "${#S3_BUCKET}" -lt 3 ] || [ "${#S3_BUCKET}" -gt 63 ]; then
    echo "Invalid S3 bucket name length" >&2
    exit 1
fi

# Listing explicitly distinguishes a missing bucket from a failed S3 request.
existing=$(aws --endpoint-url "$S3_ENDPOINT" s3api list-buckets \
    --query "Buckets[?Name=='$S3_BUCKET'].Name | [0]" --output text)
case "$existing" in
    "$S3_BUCKET") ;;
    None)
        aws --endpoint-url "$S3_ENDPOINT" s3api create-bucket --bucket "$S3_BUCKET"
        ;;
    *)
        echo "Unexpected list-buckets result: $existing" >&2
        exit 1
        ;;
esac
aws --endpoint-url "$S3_ENDPOINT" s3api head-bucket --bucket "$S3_BUCKET"
