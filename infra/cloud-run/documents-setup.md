# Private document storage and malware scanning (D38)

**Status: prepared, not run.** These steps create live resources in
`recourse-513902`. Run them from a signed-in `gcloud` session, review each one first,
and record the date and outcome under task 10.11. Nothing here has been created yet.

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
