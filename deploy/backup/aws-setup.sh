#!/usr/bin/env bash
# The place of the copies in AWS, and an access that reaches only it (B-097).
# Derived from https://github.com/gresendesa/postgres-restic-s3-backup
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage: aws-setup.sh plan | create | key

  plan    show the account and the names; changes nothing
  create  create the bucket and the IAM user; can be repeated
  key     create the access key of that user, in secrets/aws-credentials

Settings: AWS_PROFILE (an administrator; default: bootstrap), AWS_REGION (us-east-1),
ENVIRONMENT (production), BUCKET, and IAM_USER.
The server never receives the administrator profile.
USAGE
}

fail() { echo "Error: $*" >&2; exit 1; }

FOLDER="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
SECRETS_DIR="${SECRETS_DIR:-$FOLDER/secrets}"
export AWS_PROFILE="${AWS_PROFILE:-bootstrap}" AWS_PAGER=""
REGION="${AWS_REGION:-us-east-1}"
ENVIRONMENT="${ENVIRONMENT:-production}"
OLD_VERSIONS_DAYS=90

names() {
  [[ "$ENVIRONMENT" =~ ^[a-z0-9][a-z0-9-]{0,19}$ ]] || fail "ENVIRONMENT has only lowercase letters, digits, and hyphens"
  ACCOUNT="$(aws sts get-caller-identity --query Account --output text)" || fail "no access with the profile $AWS_PROFILE"
  BUCKET="${BUCKET:-mdbind-backup-$ACCOUNT-$REGION-$ENVIRONMENT}"
  IAM_USER="${IAM_USER:-$ENVIRONMENT-mdbind-backup}"
  PREFIX="$ENVIRONMENT/mdbind/restic"
}

# found | absent; anything else, such as a bucket of another account, stops here.
bucket_state() {
  local answer
  if answer="$(aws s3api head-bucket --bucket "$BUCKET" --expected-bucket-owner "$ACCOUNT" 2>&1)"; then
    echo found
  elif [[ "$answer" == *"(404)"* ]]; then
    echo absent
  else
    fail "the bucket $BUCKET cannot be used: $answer"
  fi
}

user_state() {
  local answer
  if answer="$(aws iam get-user --user-name "$IAM_USER" 2>&1)"; then
    echo found
  elif [[ "$answer" == *NoSuchEntity* ]]; then
    echo absent
  else
    fail "the user $IAM_USER cannot be read: $answer"
  fi
}

plan() {
  local bucket user
  bucket="$(bucket_state)"
  user="$(user_state)"
  cat <<PLAN
Account:  $ACCOUNT
Region:   $REGION
Bucket:   $BUCKET ($bucket)
IAM user: $IAM_USER ($user)
Access:   read, write, and delete in s3://$BUCKET/$PREFIX/, and nothing else
Versions: what is deleted stays for $OLD_VERSIONS_DAYS days; this user cannot remove it
For restic: RESTIC_REPOSITORY=s3:s3.$REGION.amazonaws.com/$BUCKET/$PREFIX
PLAN
}

policy() {
  cat <<POLICY
{"Version": "2012-10-17", "Statement": [
  {"Sid": "Bucket", "Effect": "Allow", "Action": "s3:GetBucketLocation", "Resource": "arn:aws:s3:::$BUCKET"},
  {"Sid": "List", "Effect": "Allow", "Action": "s3:ListBucket", "Resource": "arn:aws:s3:::$BUCKET",
   "Condition": {"StringLike": {"s3:prefix": ["$PREFIX", "$PREFIX/*"]}}},
  {"Sid": "Objects", "Effect": "Allow", "Action": ["s3:GetObject", "s3:PutObject", "s3:DeleteObject"],
   "Resource": "arn:aws:s3:::$BUCKET/$PREFIX/*"}
]}
POLICY
}

only_https() {
  cat <<POLICY
{"Version": "2012-10-17", "Statement": [
  {"Sid": "OnlyHttps", "Effect": "Deny", "Principal": "*", "Action": "s3:*",
   "Resource": ["arn:aws:s3:::$BUCKET", "arn:aws:s3:::$BUCKET/*"], "Condition": {"Bool": {"aws:SecureTransport": "false"}}}
]}
POLICY
}

create() {
  plan
  local tag bucket user
  bucket="$(bucket_state)"
  user="$(user_state)"
  # Something with the same name that this script did not make is never changed.
  if [[ "$bucket" == found ]]; then
    tag="$(aws s3api get-bucket-tagging --bucket "$BUCKET" --query "TagSet[?Key=='mdbind-backup'].Value" --output text 2>/dev/null || true)"
    [[ "$tag" == "$ENVIRONMENT" ]] || fail "the bucket $BUCKET exists, and was not made by this script"
  fi
  if [[ "$user" == found ]]; then
    tag="$(aws iam list-user-tags --user-name "$IAM_USER" --query "Tags[?Key=='mdbind-backup'].Value" --output text)"
    [[ "$tag" == "$ENVIRONMENT" ]] || fail "the user $IAM_USER exists, and was not made by this script"
  fi
  if [[ "$bucket" == absent ]]; then
    local place=()
    [[ "$REGION" == us-east-1 ]] || place=(--create-bucket-configuration "LocationConstraint=$REGION")
    aws s3api create-bucket --bucket "$BUCKET" --region "$REGION" --object-ownership BucketOwnerEnforced "${place[@]}" >/dev/null
    aws s3api put-bucket-tagging --bucket "$BUCKET" --tagging "TagSet=[{Key=mdbind-backup,Value=$ENVIRONMENT}]"
  fi
  aws s3api put-public-access-block --bucket "$BUCKET" --public-access-block-configuration \
    BlockPublicAcls=true,IgnorePublicAcls=true,BlockPublicPolicy=true,RestrictPublicBuckets=true
  aws s3api put-bucket-versioning --bucket "$BUCKET" --versioning-configuration Status=Enabled
  aws s3api put-bucket-encryption --bucket "$BUCKET" --server-side-encryption-configuration \
    '{"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}'
  aws s3api put-bucket-lifecycle-configuration --bucket "$BUCKET" --lifecycle-configuration \
    "{\"Rules\": [{\"ID\": \"old-versions\", \"Status\": \"Enabled\", \"Filter\": {}, \"NoncurrentVersionExpiration\": {\"NoncurrentDays\": $OLD_VERSIONS_DAYS}, \"AbortIncompleteMultipartUpload\": {\"DaysAfterInitiation\": 7}}]}" >/dev/null
  aws s3api put-bucket-policy --bucket "$BUCKET" --policy "$(only_https)"
  [[ "$user" == found ]] || aws iam create-user --user-name "$IAM_USER" --tags "Key=mdbind-backup,Value=$ENVIRONMENT" >/dev/null
  aws iam put-user-policy --user-name "$IAM_USER" --policy-name only-the-backup-of-mdbind --policy-document "$(policy)"
  echo "Ready: s3://$BUCKET/$PREFIX"
}

key() {
  local file="$SECRETS_DIR/aws-credentials" id secret
  [[ ! -e "$file" ]] || fail "$file exists"
  [[ "$(user_state)" == found ]] || fail "the user $IAM_USER does not exist; run: aws-setup.sh create"
  umask 077
  mkdir -p "$SECRETS_DIR"
  : > "$file"  # before the key: a folder that cannot be written must not leave a key that nobody has
  if ! read -r id secret < <(aws iam create-access-key --user-name "$IAM_USER" \
      --query 'AccessKey.[AccessKeyId,SecretAccessKey]' --output text) || [[ -z "$secret" ]]; then
    rm -f "$file"
    fail "the key was not created"
  fi
  printf '[default]\naws_access_key_id = %s\naws_secret_access_key = %s\n' "$id" "$secret" > "$file"
  echo "Key of $IAM_USER written to $file, and not shown"
}

case "${1:-}" in
  plan | create | key) names; "$1" ;;
  -h | --help) usage ;;
  *) usage >&2; exit 2 ;;
esac
