# StudyHub — Repeatable AWS CLI Operations

This document is the AWS CLI deliverable for the StudyHub course project. It
records the read-only and round-trip operations used to inspect and verify the
live deployment at <https://studyhubs.duckdns.org>, explains the reusable
scripts, and lists the exact commands used to capture evidence.

Everything here runs against the real account. No credentials, account IDs, or
secrets are stored in the repository; on EC2 the instance role
(`StudyHub-EC2-Role`) supplies temporary credentials through the instance
metadata service.

| Item | Value |
| --- | --- |
| Region | `us-east-1` (as set by `AWS_REGION` in `.env`) |
| Bucket | `studyhub-materials-1` (private, Block Public Access on) |
| Instance role | `StudyHub-EC2-Role` |
| Instance | Amazon Linux 2023, Elastic IP `44.196.208.78` |
| App directory | `/opt/studyhub` |

---

## 1. Prerequisites

1. **AWS CLI v2** on the machine that runs the commands:

   ```bash
   aws --version          # aws-cli/2.x ...
   ```

   Amazon Linux 2023 already ships v2. On a workstation install it from
   <https://docs.aws.amazon.com/cli/latest/userguide/getting-started-install.html>.

2. **Credentials — never hard-coded.**
   - On the EC2 instance: nothing to configure. The instance profile is used
     automatically.
   - On a workstation: a named profile or SSO session, for example
     `aws sso login --profile studyhub` then
     `AWS_PROFILE=studyhub ./scripts/aws-inventory.sh`.
   - If `AWS_ACCESS_KEY_ID` is set in the environment the inventory script
     prints a warning and recommends the role or SSO instead.

3. **Permissions.** The identity needs only read access for the inventory:
   `sts:GetCallerIdentity`, `ec2:DescribeInstances`,
   `ec2:DescribeSecurityGroups`, `ec2:DescribeVolumes`,
   `ec2:DescribeSnapshots`, `s3:HeadBucket`, `s3:GetBucketPublicAccessBlock`,
   `s3:GetEncryptionConfiguration`, `s3:GetBucketVersioning`, `s3:ListBucket`.
   The round-trip check additionally needs `s3:PutObject`, `s3:GetObject`, and
   `s3:DeleteObject` under the chosen prefix. The live role has these on the
   materials bucket.

4. **Region and bucket.** The scripts read `AWS_REGION` and `S3_BUCKET_NAME`
   from `.env` (without sourcing it), then fall back to flags and the CLI
   configuration. No secret is read from `.env` by these scripts.

---

## 2. Operation overview

| # | Operation | AWS service | API calls | Changes state? |
| --- | --- | --- | --- | --- |
| 1 | Confirm which identity and role the CLI uses | IAM / STS | `sts get-caller-identity` | No |
| 2 | Inspect the running instance, its profile, and ingress rules | EC2 | `ec2 describe-instances`, `ec2 describe-security-groups` | No |
| 3 | Inspect attached EBS volumes and their snapshots | EBS (EC2 API) | `ec2 describe-volumes`, `ec2 describe-snapshots` | No |
| 4 | Verify S3 protection settings and object inventory | S3 | `s3api head-bucket`, `s3api get-public-access-block`, `s3api get-bucket-encryption`, `s3api get-bucket-versioning`, `s3 ls --summarize` | No |
| 5 | Prove write/read/delete access with a throwaway object | S3 | `s3api put-object`, `head-object`, `get-object`, `delete-object` | Creates and deletes **one** namespaced test object |

Operations 1–4 are bundled in `scripts/aws-inventory.sh`; operation 5 is
`scripts/s3-roundtrip.sh`. Both are idempotent: running them repeatedly leaves
no residue (the round-trip deletes its own object).

---

## 3. Operation 1 — Caller identity (IAM / STS)

```bash
aws sts get-caller-identity --output table
```

Expected shape (values differ per account and instance):

```
-------------------------------------------------------------------
|                       GetCallerIdentity                         |
+---------+-------------------------------------------------------+
|  Account|  123456789012                                         |
|  Arn    |  arn:aws:sts::123456789012:assumed-role/              |
|         |  StudyHub-EC2-Role/i-0123456789abcdef0                |
|  UserId |  AROAXXXXXXXXXXXXXXXXX:i-0123456789abcdef0            |
+---------+-------------------------------------------------------+
```

Why it matters: it proves the CLI is using the **instance role**, not a static
access key, and it identifies the account and role that every later call runs
under. If this fails, nothing else will work — check the instance profile or
the SSO session first.

---

## 4. Operation 2 — EC2 instance and security groups

```bash
TOKEN="$(curl -fsS -X PUT \
  -H 'X-aws-ec2-metadata-token-ttl-seconds: 60' \
  http://169.254.169.254/latest/api/token)"
INSTANCE_ID="$(curl -fsS -H "X-aws-ec2-metadata-token: $TOKEN" \
  http://169.254.169.254/latest/meta-data/instance-id)"

aws ec2 describe-instances \
  --instance-ids "$INSTANCE_ID" \
  --query 'Reservations[].Instances[].{
      State:State.Name,
      Type:InstanceType,
      AZ:Placement.AvailabilityZone,
      PublicIP:PublicIpAddress,
      PrivateIP:PrivateIpAddress,
      Image:ImageId,
      Key:KeyName,
      IAM:IamInstanceProfile.Arn}' \
  --output table
```

The script does the metadata lookup once (IMDSv2, 2-second timeout) and reuses
the token, so prefer:

```bash
./scripts/aws-inventory.sh
```

Expected shape:

```
-------------------------------------------------------------
|                    DescribeInstances                      |
+--------+-------------------+------------+----------------+
|  AZ    |      Image        |  PrivateIP |   PublicIP     |
+--------+-------------------+------------+----------------+
|  ...   |  ami-...          |  10.0.x.x  |  44.196.208.78 |
+--------+-------------------+------------+----------------+
```

Ingress rules are read with:

```bash
aws ec2 describe-security-groups \
  --group-ids <sg-id> \
  --query 'SecurityGroups[].IpPermissions[].{
      Protocol:IpProtocol,From:FromPort,To:ToPort,CIDR:IpRanges[0].CidrIp}' \
  --output table
```

Expected: 22 from the administrator IP, 80/443 from `0.0.0.0/0`, and **no**
rule for 5432 or 8000. PostgreSQL is reachable only on the Docker network.

---

## 5. Operation 3 — EBS volumes and snapshots

```bash
aws ec2 describe-volumes \
  --filters "Name=attachment.instance-id,Values=<instance-id>" \
  --query 'Volumes[].{
      ID:VolumeId,Size:Size,Type:VolumeType,State:State,
      Device:Attachments[0].Device,Encrypted:Encrypted,
      DeleteOnTermination:Attachments[0].DeleteOnTermination}' \
  --output table

aws ec2 describe-snapshots --owner-ids self \
  --filters "Name=volume-id,Values=<volume-id>" \
  --query 'Snapshots[].{
      ID:SnapshotId,Volume:VolumeId,Started:StartTime,
      State:State,SizeGB:VolumeSize}' \
  --output table
```

Expected: two volumes — the root volume and the 30 GB data volume mounted at
`/mnt/studyhub-data`. `Encrypted` should be `True`; `DeleteOnTermination`
should be `False` for the data volume so terminating the instance does not
silently destroy the database. The snapshot query may legitimately return an
empty table; snapshots are recommended but were not part of the initial
deployment.

---

## 6. Operation 4 — S3 protection settings and inventory

```bash
aws s3api head-bucket --bucket studyhub-materials-1
aws s3api get-public-access-block --bucket studyhub-materials-1
aws s3api get-bucket-encryption --bucket studyhub-materials-1
aws s3api get-bucket-versioning --bucket studyhub-materials-1
aws s3 ls s3://studyhub-materials-1 --recursive --summarize
```

Expected shape:

```
{
    "PublicAccessBlockConfiguration": {
        "BlockPublicAcls": true,
        "IgnorePublicAcls": true,
        "BlockPublicPolicy": true,
        "RestrictPublicBuckets": true
    }
}
```

- `head-bucket` prints nothing and exits 0 when the bucket exists and is
  reachable; a `403` means "exists but no access", `404` means "missing".
- Encryption should report `AES256` (or `aws:kms` if you switched).
- Versioning is optional; the live bucket does not enable it.
- `s3 ls --summarize` ends with `Total Objects` and `Total Size`. Object keys
  are shaped `materials/user-<id>/course-<id>/<uuid>.<ext>`.

A private bucket is the point: the app never makes an object public. Users
download through short-lived presigned URLs generated by the app.

---

## 7. Operation 5 — S3 round trip (`scripts/s3-roundtrip.sh`)

This is the write-path check. It creates a small file, uploads it with
server-side encryption, verifies the metadata, downloads it, compares SHA-256
checksums, and deletes exactly that object.

```bash
cd /opt/studyhub
./scripts/s3-roundtrip.sh --bucket studyhub-materials-1
```

Expected output:

```
StudyHub S3 round trip
Bucket:  studyhub-materials-1
Region:  us-east-1
Key:     ops-checks/studyhub-roundtrip-20261219T101500Z-12345.txt
Time:    2026-12-19T10:15:00Z

PASS  put-object uploaded <size> bytes
PASS  head-object size=<size> encryption=AES256 metadata=roundtrip
PASS  get-object checksum matches (3f...)
PASS  delete-object removed the test object

All S3 round-trip checks passed.
```

Options:

| Flag | Default | Meaning |
| --- | --- | --- |
| `--bucket NAME` | `S3_BUCKET_NAME` from `.env` | Target bucket |
| `--region REGION` | `AWS_REGION` / CLI config | Signing region |
| `--prefix PREFIX` | `ops-checks` | Key prefix for the throwaway object |
| `--keep` | off | Leave the object for inspection in the console |
| `-h`, `--help` | — | Usage |

Exit codes: `0` all four checks passed, `1` a check failed, `2` usage or
configuration error (missing CLI, region, or bucket).

---

## 8. Reusable script: `scripts/aws-inventory.sh`

```bash
cd /opt/studyhub
./scripts/aws-inventory.sh                                   # role + .env defaults
./scripts/aws-inventory.sh --bucket studyhub-materials-1     # explicit bucket
./scripts/aws-inventory.sh --instance-id i-0123456789abcdef0 # from a workstation
AWS_PROFILE=studyhub ./scripts/aws-inventory.sh              # named profile
```

| Input | Source | Required |
| --- | --- | --- |
| Region | `--region`, `AWS_REGION`, `.env`, `aws configure get region` | Yes (fails with exit 2 if absent) |
| Bucket | `--bucket`, `S3_BUCKET_NAME`, `.env` | No — S3 section is skipped with a note |
| Instance ID | `--instance-id`, then IMDSv2 | No — EC2/EBS sections are skipped off EC2 |

What it prints: one header (region, bucket, UTC time), then sections 1–6 —
identity, instance summary, ingress rules, volumes, snapshots, bucket
protection, object totals. Each AWS call is wrapped independently: one failure
prints `FAILED: ...`, increments a counter, and the remaining checks still run.
The script exits `1` if any check failed, `0` when all ran, `2` on a usage
error.

Safety properties:

- `set -uo pipefail` and quoted expansions; no destructive subcommand exists in
  the file — `grep -nE 'create|delete|terminate|put-object|modify' scripts/aws-inventory.sh`
  matches only the header comment.
- IMDS calls time out after 2 seconds, so the script does not hang on a
  workstation or a container without metadata access.
- `.env` is parsed, never sourced, so values containing spaces or shell
  metacharacters cannot execute.
- No credentials are read, printed, or stored.

---

## 9. Capturing evidence

Run this on the EC2 instance. It writes plain-text transcripts that can be
pasted into the submission:

```bash
cd /opt/studyhub
mkdir -p ~/aws-cli-evidence

{
  echo "== date =="; date -u
  echo "== aws version =="; aws --version
  echo "== inventory =="; ./scripts/aws-inventory.sh
  echo "== s3 round trip =="; ./scripts/s3-roundtrip.sh
} 2>&1 | tee ~/aws-cli-evidence/aws-cli-$(date -u +%Y%m%dT%H%M%SZ).txt
```

The scripts read `.env` from the current directory, so `cd /opt/studyhub` first.
Do **not** run them with `sudo`; the role credentials are available to
`ec2-user` and root-owned output files are harder to copy back.

| # | Evidence | Where it comes from | Captured |
| --- | --- | --- | --- |
| 1 | Caller identity shows `StudyHub-EC2-Role` | inventory section 1 | [ ] |
| 2 | Instance state, type, Elastic IP | inventory section 2 | [ ] |
| 3 | Security groups have no 5432/8000 rule | inventory section 2b | [ ] |
| 4 | 30 GB data volume attached and not delete-on-termination | inventory section 3 | [ ] |
| 5 | Snapshot table or the explicit "no snapshots" note | inventory section 4 | [ ] |
| 6 | Block Public Access all `true`, encryption `AES256` | inventory section 5 | [ ] |
| 7 | Object count and total size | inventory section 6 | [ ] |
| 8 | Four `PASS` lines from the round trip, object deleted | round-trip output | [ ] |
| 9 | Transcript file path and UTC timestamp | `tee` output | [ ] |

Copy the transcript back to the workstation with:

```powershell
scp -i StudyHub-Key.pem ec2-user@44.196.208.78:~/aws-cli-evidence/aws-cli-*.txt .
```

---

## 10. AWS CLI compared with the AWS Management Console

**Advantage — repeatability and auditability.** The same command produces the
same structured output on every run and on every machine, so a deployment can
be checked before and after a change, scheduled from cron/systemd, or replayed
by a grader. Console clicks leave no artefact in the repository; the two
scripts here are versioned, reviewed, and can be diffed. The round-trip check
is a good example: four API calls plus a checksum comparison that a human
would otherwise have to perform by hand in the browser.

**Limitation — discovery and context.** The CLI only answers the question you
already know how to ask. It needs the exact API name, filter syntax, and
permission for each call, and it does not show relationships visually — for
example, which security group is attached to which interface, or how a bucket
policy interacts with an IAM role. When diagnosing something unfamiliar, the
Console's search, graphs, and "why is this denied" hints are faster. That is
why the deployment used the Console for the initial resource creation and the
CLI for verification and repeatable checks.

A second practical limitation: the CLI reports what the API returns, not what
the application experiences. A successful `s3api put-object` proves the role
and bucket, but not that the website's upload form works end to end. Both
paths were tested separately.

---

## 11. Security notes

- No access keys, account IDs, or secrets appear in the scripts, this document,
  or the deploy archive. Credentials come from the instance profile.
- The inventory is read-only; the round-trip creates one object under
  `ops-checks/` and deletes it in an `EXIT` trap even when a check fails.
- The scripts never call `s3 rm --recursive`, `ec2 terminate-instances`,
  `delete-volume`, or any other destructive operation.
- `aws s3api head-bucket` is used instead of `s3 ls` for the existence check so
  a missing bucket is a clean failure rather than an empty listing.
- Static keys, if ever used on a workstation, should live in
  `~/.aws/credentials` (mode 600) or an SSO cache — never in `.env`, the
  repository, or a shell history file.

---

## 12. Rubric mapping

| Requirement | Where it is satisfied |
| --- | --- |
| At least three meaningful operations | Sections 3–7: identity, EC2, EBS, S3 settings, S3 round trip |
| Across at least two AWS services | STS/IAM, EC2, EBS, S3 |
| At least one reusable script or command sequence | `scripts/aws-inventory.sh`, `scripts/s3-roundtrip.sh` |
| Comments explaining the script | Header blocks and inline comments in both scripts |
| Inputs documented | Section 8 table and each script's `--help` |
| Expected results documented | Expected-output blocks in sections 3–7 and exit codes |
| Safe error handling | `set -uo pipefail`, per-call failure counting, IMDS timeouts, `EXIT` trap cleanup, exit codes 0/1/2 |
| No embedded credentials | Section 11; role/SSO only |
| Advantage vs Console | Section 10 |
| Limitation vs Console | Section 10 |
