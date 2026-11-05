# Cloud Run deployment plan (task 1.4 documentation)

**Status: documentation only. Nothing in this file has been run.** The
workspace has no GCP or AWS credentials, so no service, queue, scheduler job or
IAM binding exists yet, and no model, region or account check has been done.
Deployment itself is task 1.5. The credentialed smoke tests at the end are
evidence for task 10.11 and remain open.

The stack is fixed by D20, D24, D30 and D35 in
`docs/06-research-and-decisions.md`. All GCP resources are in `europe-west1`.
AWS Bedrock and SES stay in `us-east-1`. The commands below use shell
variables, so no project-specific value is hardcoded:

```sh
export PROJECT=<gcp-project-id>
export REGION=europe-west1
export QUEUE=recourse-jobs
export API_SA=recourse-api@$PROJECT.iam.gserviceaccount.com           # API runtime identity
export WORKER_SA=recourse-worker@$PROJECT.iam.gserviceaccount.com     # worker runtime identity
export TASKS_SA=recourse-tasks-invoker@$PROJECT.iam.gserviceaccount.com   # OIDC identity on Cloud Tasks wakes
export SCHED_SA=recourse-scheduler@$PROJECT.iam.gserviceaccount.com      # OIDC identity on reconcile calls
```

## 1. Services

| Service | Image entry point | Access | Scaling | Timeout |
| --- | --- | --- | --- | --- |
| `recourse-api` | `gunicorn app.main:app -k uvicorn.workers.UvicornWorker` | Public (every request needs a Clerk token) | `--min-instances=1` | default |
| `recourse-worker` | `gunicorn app.workers.service:app -k uvicorn.workers.UvicornWorker --timeout 300` | **Private**: `--no-allow-unauthenticated` | `--min-instances=0` | `--timeout=300` |

```sh
gcloud run deploy recourse-api --region=$REGION --service-account=$API_SA \
  --min-instances=1 --allow-unauthenticated --image=<api-image>

gcloud run deploy recourse-worker --region=$REGION --service-account=$WORKER_SA \
  --min-instances=0 --timeout=300 --no-allow-unauthenticated --image=<worker-image>
```

The worker has no unauthenticated path and no health route. Consider
`--ingress=internal` for it. Google lists Cloud Tasks and Cloud Scheduler
among sources treated as internal for services in the same project; confirm
this before relying on it.

### Environment (both services unless noted)

| Variable | Value |
| --- | --- |
| `ENVIRONMENT` | `staging` or `production` |
| `GCP_PROJECT_ID` | `$PROJECT` |
| `VERTEX_LOCATION` / `AWS_REGION` | `europe-west1` / `us-east-1` |
| `PRIMARY_MODEL`, `BULK_MODEL`, `FALLBACK_MODEL` | from the stack steering, unless 10.11 shows a different ID is required (see section 5) |
| `CLERK_JWKS_URL`, `CLERK_ISSUER`, `CLERK_AUTHORIZED_PARTIES` | API only |
| `WORKER_DISPATCH_MODE` | `cloud_tasks` |
| `CLOUD_TASKS_LOCATION` / `CLOUD_TASKS_QUEUE` | `europe-west1` / `$QUEUE` |
| `WORKER_SERVICE_URL` | the worker's `run.app` URL |
| `WORKER_OIDC_AUDIENCE` | the worker URL (or leave empty to default to it) |
| `WORKER_TASKS_SERVICE_ACCOUNT` | `$TASKS_SA` |
| `WORKER_INVOKER_SERVICE_ACCOUNTS` | worker only: `$TASKS_SA,$SCHED_SA` |
| `WORKER_TRUST_CLOUD_RUN_IAM` | worker only: `true`, valid only because the service is private with the invoker IAM check on |
| `TEST_AUTH_SECRET`, `WORKER_DEV_AUTH_SECRET` | **never set** in a deployment |

Database credentials and the Cloud SQL connection (IAM auth via
`cloud-sql-python-connector`) belong to task 1.5. Secrets come from Secret
Manager, not from this file.

## 2. Cloud Tasks queue

```sh
gcloud tasks queues create $QUEUE --location=$REGION \
  --max-attempts=10 --min-backoff=10s --max-backoff=300s --max-doublings=4
```

The application sets each task's dispatch deadline to 360 s
(`CLOUD_TASKS_DISPATCH_DEADLINE_SECONDS`). Google caps HTTP-task deadlines at
30 minutes, and a longer Cloud Run timeout does not extend the deadline. The
task name is `job-<job_id>-<dispatch_seq>`, so a repeated dispatch of the same
wake returns `AlreadyExists`, which the app treats as already dispatched.
Retries are harmless because the worker claims each job under a fenced lease.
If the queue gives up, the reconcile sweep re-wakes the job.

## 3. Reconcile schedule (Cloud Scheduler)

```sh
gcloud scheduler jobs create http recourse-reconcile --location=$REGION \
  --schedule="* * * * *" --http-method=POST \
  --uri="<worker-url>/tasks/reconcile" \
  --headers=Content-Type=application/json --message-body='{}' \
  --oidc-service-account-email=$SCHED_SA --oidc-token-audience="<worker-url>"
```

Each call is bounded (`WORKER_RECONCILE_BATCH_LIMIT`, default 50). The sweep
returns 503 while dispatch is not configured, so a misconfiguration shows up
as a failing scheduler job and is not hidden.

## 4. IAM bindings (least privilege)

```sh
# Only the two invoker identities may call the private worker.
gcloud run services add-iam-policy-binding recourse-worker --region=$REGION \
  --member=serviceAccount:$TASKS_SA --role=roles/run.invoker
gcloud run services add-iam-policy-binding recourse-worker --region=$REGION \
  --member=serviceAccount:$SCHED_SA --role=roles/run.invoker

# The API (send path) and the worker (reconcile) enqueue wakes on this queue only.
for SA in $API_SA $WORKER_SA; do
  gcloud tasks queues add-iam-policy-binding $QUEUE --location=$REGION \
    --member=serviceAccount:$SA --role=roles/cloudtasks.enqueuer
  # Creating a task whose OIDC token is minted for TASKS_SA requires actAs on it.
  gcloud iam service-accounts add-iam-policy-binding $TASKS_SA \
    --member=serviceAccount:$SA --role=roles/iam.serviceAccountUser
done

# Cloud Scheduler creating OIDC tokens for SCHED_SA: grant the scheduler job's
# creator actAs on SCHED_SA. Check that the Cloud Tasks and Cloud Scheduler
# service agents hold their default service-agent roles (token creation).
```

No other principal should hold `roles/run.invoker` on the worker. The app
enforces the same allowlist independently through
`WORKER_INVOKER_SERVICE_ACCOUNTS`.

## 5. Credentialed checks: task 10.11 evidence (NOT RUN)

Run these once credentials exist. Record the date, the command, the exact
model or resource ID returned, the region and the outcome. A configured name,
a passing unit test or `GET /v1/operator/capabilities` is not evidence of live
access.

1. **Capability snapshot.** Call `GET /v1/operator/capabilities` as an
   operator on each service and keep the JSON. Every required capability
   should be `configured`; the report marks live access `not_verified`.
2. **Vertex AI primary model, `europe-west1`.** Make a one-token completion
   through the real LiteLLM path:
   ```sh
   uv run python -c "import litellm; print(litellm.completion(model='vertex_ai/gemini-3.8-flash', vertex_project='$PROJECT', vertex_location='europe-west1', messages=[{'role':'user','content':'ping'}], max_tokens=5).model)"
   ```
   Record whether the model ID resolves in `europe-west1` or only in another
   location such as `global`. If it is not served in `europe-west1`, stop and
   record a decision. Do not silently change the region (D24).
3. **Bedrock bulk and fallback models, `us-east-1`.**
   `aws bedrock list-foundation-models --region us-east-1 --by-provider anthropic`
   shows the model and whether it needs an inference profile. Then make a
   one-token LiteLLM call with `aws_region_name='us-east-1'` for each model.
   If only a cross-region inference-profile ID works, record that ID and its
   routing scope as a decision before changing `BULK_MODEL` or
   `FALLBACK_MODEL`. Also confirm the account has model access enabled.
4. **Clerk.** Sign in through the deployed frontend and call `/v1/my-agent`
   with the real session token. Confirm that an expired token and a token
   with a wrong `azp` are both refused.
5. **Worker invocation.**
   - An unauthenticated `curl -X POST <worker-url>/tasks/process-job` is
     refused by Cloud Run.
   - A token for a principal outside the allowlist
     (`gcloud auth print-identity-token --audiences=<worker-url>`) is refused.
   - Log the form of the forwarded `Authorization` header (whether the
     signature is redacted) without logging the token. This confirms or
     refutes the `WORKER_TRUST_CLOUD_RUN_IAM` assumption.
6. **Cloud Tasks wake end to end.** Send one real request through the API.
   Confirm that the response has `dispatch_state=dispatched`, the queue shows
   `job-<id>-0`, the worker log shows the claim, and the job ends `done` with
   exactly one reply. Re-dispatching the same wake name returns
   `AlreadyExists`.
7. **Recovery.** Stop the worker mid-step (or make the model call fail) and
   confirm the Cloud Tasks retry or the reconcile sweep completes the job with
   one output. Then pause the queue, send a request, resume the queue, and
   confirm the sweep re-wakes the job.
8. **Limits.** Measure real step durations against the 240 s step budget, the
   300 s request timeout and the 360 s dispatch deadline (task 3.7).
