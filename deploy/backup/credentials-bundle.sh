#!/usr/bin/env bash
# One file with everything that opens the copies, for the vault of the administrator (B-097).
# Derived from https://github.com/gresendesa/postgres-restic-s3-backup
set -Eeuo pipefail

usage() {
  cat <<'USAGE'
Usage: credentials-bundle.sh password | create FILE | validate FILE | install FILE DATA_DIR

  password  create the password of restic, in secrets/restic-password
  create    write the bundle from .env and secrets/
  validate  say whether a bundle is complete; shows no value
  install   on a new machine: write .env and secrets/ from a bundle, for the server in DATA_DIR

The bundle is NOT encrypted. Keep it in a vault, and delete the file after that.
Without the password of restic, nobody opens the copies.
USAGE
}

FORMAT='# mdbind-restic-bundle-v1'
SETTINGS=(AWS_DEFAULT_REGION RESTIC_REPOSITORY BACKUP_ENVIRONMENT BACKUP_INTERVAL_SECONDS BACKUP_RETRY_SECONDS
  RESTIC_KEEP_HOURLY RESTIC_KEEP_DAILY RESTIC_KEEP_WEEKLY RESTIC_KEEP_MONTHLY)
SECRETS=(RESTIC_PASSWORD AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY)
FOLDER="$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)"
ENV_FILE="${ENV_FILE:-$FOLDER/.env}"
SECRETS_DIR="${SECRETS_DIR:-$FOLDER/secrets}"
umask 077

fail() { echo "Error: $*" >&2; exit 1; }

declare -A VALUES=()

check_values() {
  local name
  for name in "${SETTINGS[@]}" "${SECRETS[@]}"; do
    [[ -n "${VALUES[$name]:-}" ]] || fail "$name is missing"
    # Never shown. These characters mean nothing to Compose, and no value needs others.
    [[ "${VALUES[$name]}" =~ ^[A-Za-z0-9:/.+=_-]+$ ]] || fail "$name has a character that is not accepted"
  done
}

password() {
  [[ ! -e "$SECRETS_DIR/restic-password" ]] || fail "$SECRETS_DIR/restic-password exists; another password would not open the copies"
  mkdir -p "$SECRETS_DIR"
  (set -o noclobber; openssl rand -hex 32 > "$SECRETS_DIR/restic-password")
  echo "Password written to $SECRETS_DIR/restic-password, and not shown"
}

create() {
  local out="$1" name keys="$SECRETS_DIR/aws-credentials"
  [[ ! -e "$out" ]] || fail "$out exists"
  for name in "$ENV_FILE" "$SECRETS_DIR/restic-password" "$keys"; do
    [[ -r "$name" ]] || fail "$name cannot be read"
  done
  for name in "${SETTINGS[@]}"; do
    VALUES[$name]="$(sed -n "s/^$name=//p" "$ENV_FILE" | tail -n 1)"
  done
  VALUES[RESTIC_PASSWORD]="$(head -n 1 "$SECRETS_DIR/restic-password")"
  VALUES[AWS_ACCESS_KEY_ID]="$(sed -n 's/^ *aws_access_key_id *= *//p' "$keys" | head -n 1)"
  VALUES[AWS_SECRET_ACCESS_KEY]="$(sed -n 's/^ *aws_secret_access_key *= *//p' "$keys" | head -n 1)"
  check_values
  {
    echo "$FORMAT"
    for name in "${SETTINGS[@]}" "${SECRETS[@]}"; do echo "$name=${VALUES[$name]}"; done
  } > "$out"
  echo "Bundle written to $out. Keep it in a vault, and delete this file."
}

read_bundle() {
  local line
  [[ -r "$1" ]] || fail "$1 cannot be read"
  IFS= read -r line < "$1" || true
  [[ "${line%$'\r'}" == "$FORMAT" ]] || fail "$1 is not a bundle of this version"
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"  # a vault may change the line breaks
    [[ "$line" == *=* ]] && VALUES["${line%%=*}"]="${line#*=}"
  done < <(tail -n +2 "$1")
  check_values
}

validate() { read_bundle "$1"; echo "The bundle is complete."; }

install() {
  local data="$2" name
  [[ "$data" == /* ]] || fail "DATA_DIR must be a complete path"
  [[ ! -e "$ENV_FILE" && ! -e "$SECRETS_DIR" ]] || fail "$ENV_FILE or $SECRETS_DIR exists"
  read_bundle "$1"
  mkdir -p "$SECRETS_DIR"
  {
    echo "MDBIND_DATA=$data"
    for name in BACKUP_USER BACKUP_NETWORK BACKUP_BUILD_NETWORK; do  # of this machine, and not of the bundle
      [[ -z "${!name:-}" ]] || echo "$name=${!name}"
    done
    for name in "${SETTINGS[@]}"; do echo "$name=${VALUES[$name]}"; done
  } > "$ENV_FILE"
  echo "${VALUES[RESTIC_PASSWORD]}" > "$SECRETS_DIR/restic-password"
  printf '[default]\naws_access_key_id = %s\naws_secret_access_key = %s\n' \
    "${VALUES[AWS_ACCESS_KEY_ID]}" "${VALUES[AWS_SECRET_ACCESS_KEY]}" > "$SECRETS_DIR/aws-credentials"
  echo "Installed in $ENV_FILE and $SECRETS_DIR"
}

case "${1:-}:$#" in
  password:1) password ;;
  create:2 | validate:2) "$1" "$2" ;;
  install:3) install "$2" "$3" ;;
  -h:1 | --help:1) usage ;;
  *) usage >&2; exit 2 ;;
esac
