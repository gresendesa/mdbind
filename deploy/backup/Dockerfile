# Backup of an MdBind Memory Server with restic (B-097).
# Derived from https://github.com/gresendesa/postgres-restic-s3-backup
# Build from the root of the repository: the image has the mdb of this copy of the code.
FROM python:3.12-slim-bookworm

ARG RESTIC_VERSION=0.18.1
ARG RESTIC_SHA256_AMD64=680838f19d67151adba227e1570cdd8af12c19cf1735783ed1ba928bc41f363d
ARG RESTIC_SHA256_ARM64=87f53fddde38764095e9c058a3b31834052c37e5826d2acf34e18923c006bd45

RUN python - <<PY
import bz2, hashlib, platform, urllib.request
arch, digest = {"x86_64": ("amd64", "${RESTIC_SHA256_AMD64}"), "aarch64": ("arm64", "${RESTIC_SHA256_ARM64}")}[platform.machine()]
url = f"https://github.com/restic/restic/releases/download/v${RESTIC_VERSION}/restic_${RESTIC_VERSION}_linux_{arch}.bz2"
packed = urllib.request.urlopen(url, timeout=120).read()
assert hashlib.sha256(packed).hexdigest() == digest, "restic: wrong checksum"
open("/usr/local/bin/restic", "wb").write(bz2.decompress(packed))
PY
RUN chmod 0755 /usr/local/bin/restic && restic version

COPY pyproject.toml README.md LICENSE MANIFEST.in llms.txt /src/
COPY src /src/src
RUN pip install --no-cache-dir "/src[server]" && rm -rf /src && mdb --version

COPY deploy/backup/mdbind-backup /usr/local/bin/mdbind-backup
# The volume of /work is born with this mode, so the container can run as any user.
RUN chmod 0755 /usr/local/bin/mdbind-backup && mkdir -m 1777 /work

ENV PYTHONDONTWRITEBYTECODE=1
ENTRYPOINT ["/usr/local/bin/mdbind-backup"]
CMD ["run"]
