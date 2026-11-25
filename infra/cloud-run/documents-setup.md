# Private document storage and malware scanning (D38)

**Status (2026-11-10): section 1 done; section 2 waits for the worker deploy.**
Created in `recourse-513902` on 2026-11-10 by `ijidai@ruhu.ai`:

- APIs: Cloud Run, SQL Admin, Cloud Tasks, Cloud Scheduler, Artifact Registry,
  Secret Manager, IAM, IAM Credentials, Cloud Build.
- Service accounts: `recourse-api`, `recourse-worker`, `recourse-tasks-invoker`,
  `recourse-scheduler`, `recourse-migrator`.
- Bucket `gs://recourse-private-documents-recourse-513902` (EUROPE-WEST1, uniform
  access, public access prevention enforced, versioning on, 7-day soft delete),
  with `roles/storage.objectUser` for the API and worker accounts only.
- Secrets in `europe-west1`: `open-alvary-api-key` (accessor: API and worker) and
  `recourse-pg-postgres-password` (no runtime accessor).
- Cloud SQL `recourse-pg`: POSTGRES_16, `db-g1-small`, europe-west1, IAM auth on,
  backups on, deletion protection on, public IP with no authorised networks
  (reach it only through the Cloud SQL connector). Database `recourse`, pgvector
  0.8.5. IAM users for the API, worker and migrator accounts, plus the owner.
  Grants: the migrator owns the schema; the API and worker get DML through default
  privileges on objects the migrator creates.

Also done on 2026-11-10:

- Artifact Registry `europe-west1/recourse`. Image built by Cloud Build from commit
  `cf4e279`: `backend@sha256:068c0f31194fc9df650abd3c2222696adc536436d114b7db824c38724ce11b09`
  (upload limited by `backend/.gcloudignore`; no `.env` files).
- Cloud Run job `recourse-migrate` (migrator identity) ran `alembic upgrade head`
  successfully to `a82cfb907a65`.
- Cloud Tasks queue `europe-west1/recourse-jobs`; the API and worker accounts may
  enqueue and act as `recourse-tasks-invoker`.
- Vertex check (5-token synthetic ping): `gemini-3.8-flash` is **not found in
  `europe-west1`** for this project; it answers only at location `global`. Per D24
  this needs an owner decision before any private data is sent; nothing was changed.

Later on 2026-11-10 (D39 approved, rates approved):

- Image `backend@sha256:3ec7fe0cbf25bbb394138a1467ee602ecc4f6d78556ff946d751f40ee01e0a52`
  (commit `bfd7fb7`).
- `recourse-worker` deployed from `infra/cloud-run/worker-service.yaml`: private
  (ingress internal, `run.invoker` only for the tasks and scheduler identities),
  ClamAV 1.4 sidecar pinned by digest, GCS storage, clamd scanning, Vertex `global`,
  approved budget rates, Open Alvary key from Secret Manager, corpus flag off.
- `roles/aiplatform.user` for the API and worker identities.
- Cloud Scheduler `recourse-reconcile` (every minute, OIDC as `recourse-scheduler`).
  First call returned 200 from the worker, so OIDC, IAM and the IAM database login work.
- An unauthenticated call to the worker URL is refused (404 at ingress).

2026-11-11 (owner ran the commands from a signed-in terminal):

- `recourse-api` deployed from `infra/cloud-run/api-service.yaml` with the owner's
  Clerk subject as operator. The org blocks `allUsers` bindings, so the invoker IAM
  check is disabled on the API only; the worker keeps its IAM check.
- AWS role `arn:aws:iam::008582146518:role/recourse-bedrock` created with the trust
  and permission policies in `infra/aws/`; `AWS_ROLE_ARN` set on both services.
- Firebase Hosting site `recourse-513902` released (`pinTag` removed: Firebase could
  not tag the Cloud Run service).
- Checks: `https://recourse-513902.web.app/` 200, `/readyz` 200 through Hosting,
  `/v1/my-agent` without a token 401, `/v1/coverage` 200.

Still open: the custom domain `getrecourse.tech` (replaces `recourse.alvary.ai`; not yet connected), a real Clerk
sign-in end to end, a live Bedrock call through federation, and the remaining
task 10.11 checks in `README.md` section 6. None of this is task 10.11 evidence until the
credentialed checks in `README.md` section 6 pass.

```sh
export PROJECT=recourse-513902
export REGION=europe-west1
export BUCKET=recourse-private-documents-$PROJECT
export WORKER_SA=recourse-worker@$PROJECT.iam.gserviceaccount.com
export API_SA=recourse-api@$PROJECT.iam.gserviceaccount.com
```

## 1. Private bucket

```sh
gcloud storage buckets create gs://$BUCKET --project=$PROJECT --location=$REGION \
  --uniform-bucket-level-access --public-access-prevention \
  --default-storage-class=STANDARD --soft-delete-duration=7d

# Originals are immutable: object versioning keeps an accidental overwrite recoverable.
gcloud storage buckets update gs://$BUCKET --versioning
```

Optional: add a customer-managed key (`--default-encryption-key`) once a Cloud KMS
key ring in `europe-west1` is approved. Retention for deleted matters follows the
approved retention policy. Do not add a lifecycle rule that deletes originals
before that policy is written.

Deleting a document in the application removes every stored generation of each
of its originals by number, after the deletion has committed. A plain delete
would only make the object noncurrent, because the bucket keeps versions. A
delete that fails keeps its storage reference and is retried by the worker's
reconcile sweep, which reports the count as `purged_originals`. Two things stay
outside the application:

- The 7-day soft-delete window still applies: a deleted original can be restored
  by a project administrator for that long, then it is gone.
- Documents deleted before this behaviour was deployed may have left noncurrent
  versions in the bucket. Their references were already cleared from the
  database, so the sweep will not find them. List them with
  `gcloud storage ls --all-versions gs://$BUCKET` and remove them once.

Grant object access only to the two runtime identities, on this bucket only:

```sh
for SA in $API_SA $WORKER_SA; do
  gcloud storage buckets add-iam-policy-binding gs://$BUCKET \
    --member=serviceAccount:$SA --role=roles/storage.objectUser
done
```

Application settings (API and worker):

| Variable | Value |
| --- | --- |
| `DOCUMENTS_STORAGE_BACKEND` | `gcs` |
| `DOCUMENTS_GCS_BUCKET` | `$BUCKET` |

The adapter uses the runtime service identity (no key file) and writes with
`ifGenerationMatch=0`, so it never overwrites an existing object.

## 2. ClamAV sidecar on the private worker

The scanner runs as a second container in the `recourse-worker` service. The worker
reaches it on `127.0.0.1:3310`, so document bytes never leave the instance. Use a
pinned, reviewed ClamAV image (for example the official `clamav/clamav` at a fixed
version digest) and record the digest in the deployment record.

Example service fragment (merge into the worker's service YAML and deploy with
`gcloud run services replace`):

```yaml
spec:
  template:
    metadata:
      annotations:
        run.googleapis.com/container-dependencies: '{"worker":["clamav"]}'
    spec:
      containers:
        - name: worker
          image: <reviewed-backend-image-digest>
          ports: [{containerPort: 8080}]
          env:
            - {name: RECOURSE_COMPONENT, value: worker}
            - {name: DOCUMENTS_SCANNER_BACKEND, value: clamd}
            - {name: DOCUMENTS_CLAMD_HOST, value: 127.0.0.1}
            - {name: DOCUMENTS_CLAMD_PORT, value: "3310"}
            - {name: DOCUMENTS_STORAGE_BACKEND, value: gcs}
            - {name: DOCUMENTS_GCS_BUCKET, value: <bucket>}
        - name: clamav
          image: <reviewed-clamav-image-digest>
          resources: {limits: {memory: 4Gi, cpu: "1"}}
          startupProbe:
            tcpSocket: {port: 3310}
            initialDelaySeconds: 30
            periodSeconds: 10
            failureThreshold: 30
```

Notes:
- ClamAV loads its signature database at start, so give the worker enough memory
  (the sidecar alone needs about 3 GiB) and expect slower cold starts. The worker
  scales to zero, so the first upload after idle waits for the sidecar's start probe.
- Keep the sidecar's `StreamMaxLength` at or above `DOCUMENTS_MAX_FILE_BYTES`
  (20 MiB). A size-limit reply is never treated as clean.
- Signatures: either rebuild the sidecar image on a schedule, or let `freshclam`
  update on start. Record which one you chose. A stale database is a security risk.
- The API service does **not** scan. Uploads stay `quarantined` until the worker's
  scan job runs.

## 3. Checks after setup (task 10.11 evidence)

1. `GET /v1/operator/capabilities`: `documents.storage` and `documents.malware_scanner`
   both `configured`.
2. Upload a small DOCX to a labelled sample matter. It moves through `quarantined`,
   `scanning`, `extracting` and `ready`.
3. Upload the EICAR test file (a harmless standard test string). It must end
   `rejected`, and no extraction must exist.
4. Stop the sidecar (or point the port elsewhere) and upload again. The job must wait
   with `blocked:scan_unavailable`, never pass.
5. Confirm the bucket has no public access: `gcloud storage buckets describe gs://$BUCKET`.
