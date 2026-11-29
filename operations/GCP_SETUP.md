# Google Cloud one-time setup (runbook — do not run without product-owner approval)

Everything below creates billable resources. Nothing in this repository runs these commands automatically.
Run them for `dev` first, then repeat for `staging` and `production` when those phases start.
Rough dev cost at low usage (check the GCP pricing calculator before approving): Cloud SQL `db-f1-micro` or
`db-g1-small` is the main fixed cost; Cloud Run, Artifact Registry, Secret Manager and Cloud Storage are
pay-per-use and near zero when idle.

```bash
# --- variables -------------------------------------------------------------
export PROJECT_ID=tsdc-dev          # placeholder, must be globally unique
export REGION=asia-south1
export SQL_INSTANCE=tsdc-pg
export BUCKET=${PROJECT_ID}-files

gcloud config set project $PROJECT_ID
gcloud config set run/region $REGION

# --- APIs -------------------------------------------------------------------
gcloud services enable run.googleapis.com sqladmin.googleapis.com \
  artifactregistry.googleapis.com secretmanager.googleapis.com \
  cloudtasks.googleapis.com storage.googleapis.com logging.googleapis.com \
  monitoring.googleapis.com servicenetworking.googleapis.com iamcredentials.googleapis.com

# --- Artifact Registry ------------------------------------------------------
gcloud artifacts repositories create tsdc --repository-format=docker --location=$REGION

# --- service accounts (least privilege) ------------------------------------
for sa in tsdc-api tsdc-web tsdc-jobs tsdc-deployer; do
  gcloud iam service-accounts create $sa
done
for sa in tsdc-api tsdc-jobs; do
  gcloud projects add-iam-policy-binding $PROJECT_ID \
    --member=serviceAccount:$sa@$PROJECT_ID.iam.gserviceaccount.com --role=roles/cloudsql.client
done

# --- Cloud SQL for PostgreSQL 16 (single zone, no HA at first) -------------
# dev may use a public IP with no authorized networks (connector only); staging/prod use private IP.
gcloud sql instances create $SQL_INSTANCE --database-version=POSTGRES_16 \
  --region=$REGION --tier=db-g1-small --storage-size=10 --storage-auto-increase \
  --backup-start-time=20:30 --enable-point-in-time-recovery
gcloud sql databases create tsdc --instance=$SQL_INSTANCE
gcloud sql users create tsdc_app --instance=$SQL_INSTANCE --password="$(openssl rand -base64 24)"
# pgcrypto and citext are created by the first Alembic migration, btree_gist by migration 0005.
# All three are on Cloud SQL's supported list; the migrate job's user needs cloudsqlsuperuser (default for
# users created with gcloud), or create them once by hand: CREATE EXTENSION btree_gist;

# --- Cloud Storage ----------------------------------------------------------
gcloud storage buckets create gs://$BUCKET --location=$REGION \
  --uniform-bucket-level-access --public-access-prevention
gcloud storage buckets update gs://$BUCKET --versioning
gcloud storage buckets add-iam-policy-binding gs://$BUCKET \
  --member=serviceAccount:tsdc-api@$PROJECT_ID.iam.gserviceaccount.com --role=roles/storage.objectAdmin
# The API signs URLs with its own identity: it needs Token Creator on itself.
gcloud iam service-accounts add-iam-policy-binding tsdc-api@$PROJECT_ID.iam.gserviceaccount.com \
  --member=serviceAccount:tsdc-api@$PROJECT_ID.iam.gserviceaccount.com --role=roles/iam.serviceAccountTokenCreator
# Browsers upload and download directly with signed URLs, so the bucket must allow the web origin.
# Replace WEB_ORIGIN with the tsdc-web URL (and later the custom domain). Never use "*".
cat > /tmp/cors.json <<JSON
[{"origin": ["WEB_ORIGIN"], "method": ["PUT", "GET"],
  "responseHeader": ["Content-Type", "x-goog-content-length-range"], "maxAgeSeconds": 3600}]
JSON
gcloud storage buckets update gs://$BUCKET --cors-file=/tmp/cors.json
# The cleanup job deletes objects of uploads that were never completed.
gcloud storage buckets add-iam-policy-binding gs://$BUCKET \
  --member=serviceAccount:tsdc-jobs@$PROJECT_ID.iam.gserviceaccount.com --role=roles/storage.objectAdmin

# --- Secret Manager ---------------------------------------------------------
printf '%s' "$(openssl rand -base64 48)" | gcloud secrets create tsdc-app-secret-key --data-file=-
printf '%s' "postgresql+psycopg://tsdc_app:PASSWORD@/tsdc?host=/cloudsql/$PROJECT_ID:$REGION:$SQL_INSTANCE" \
  | gcloud secrets create tsdc-database-url --data-file=-
for s in tsdc-app-secret-key tsdc-database-url; do
  for sa in tsdc-api tsdc-jobs; do
    gcloud secrets add-iam-policy-binding $s \
      --member=serviceAccount:$sa@$PROJECT_ID.iam.gserviceaccount.com --role=roles/secretmanager.secretAccessor
  done
done

# --- Cloud Tasks (when background work lands) ------------------------------
gcloud tasks queues create tsdc-default --location=$REGION
```

## First deploy (after setup)
```bash
IMAGE=$REGION-docker.pkg.dev/$PROJECT_ID/tsdc
TAG=$(git rev-parse --short HEAD)
gcloud auth configure-docker $REGION-docker.pkg.dev
docker build --platform linux/amd64 -f backend/Dockerfile -t $IMAGE/api:$TAG . && docker push $IMAGE/api:$TAG
docker build --platform linux/amd64 -f frontend/Dockerfile -t $IMAGE/web:$TAG frontend && docker push $IMAGE/web:$TAG
# migrations
gcloud run jobs deploy tsdc-migrate --image $IMAGE/api:$TAG --command alembic --args upgrade,head \
  --service-account tsdc-jobs@$PROJECT_ID.iam.gserviceaccount.com \
  --set-cloudsql-instances $PROJECT_ID:$REGION:$SQL_INSTANCE \
  --set-secrets DATABASE_URL=tsdc-database-url:latest,APP_SECRET_KEY=tsdc-app-secret-key:latest \
  --set-env-vars APP_ENV=dev,GCP_PROJECT_ID=$PROJECT_ID,GCS_BUCKET_FILES=$BUCKET
gcloud run jobs execute tsdc-migrate --wait
# daily housekeeping: expire unfinished uploads and stale imports (python -m app.jobs cleanup)
gcloud run jobs deploy tsdc-cleanup --image $IMAGE/api:$TAG --command python --args=-m,app.jobs,cleanup \
  --service-account tsdc-jobs@$PROJECT_ID.iam.gserviceaccount.com \
  --set-cloudsql-instances $PROJECT_ID:$REGION:$SQL_INSTANCE \
  --set-secrets DATABASE_URL=tsdc-database-url:latest,APP_SECRET_KEY=tsdc-app-secret-key:latest \
  --set-env-vars APP_ENV=dev,GCP_PROJECT_ID=$PROJECT_ID,GCS_BUCKET_FILES=$BUCKET
gcloud iam service-accounts create tsdc-scheduler
gcloud run jobs add-iam-policy-binding tsdc-cleanup --region=$REGION \
  --member=serviceAccount:tsdc-scheduler@$PROJECT_ID.iam.gserviceaccount.com --role=roles/run.invoker
gcloud scheduler jobs create http tsdc-cleanup-daily --location=$REGION --schedule="30 21 * * *" \
  --time-zone=UTC --http-method=POST \
  --uri=https://run.googleapis.com/v2/projects/$PROJECT_ID/locations/$REGION/jobs/tsdc-cleanup:run \
  --oauth-service-account-email=tsdc-scheduler@$PROJECT_ID.iam.gserviceaccount.com
# API
gcloud run deploy tsdc-api --image $IMAGE/api:$TAG \
  --service-account tsdc-api@$PROJECT_ID.iam.gserviceaccount.com \
  --add-cloudsql-instances $PROJECT_ID:$REGION:$SQL_INSTANCE \
  --set-secrets DATABASE_URL=tsdc-database-url:latest,APP_SECRET_KEY=tsdc-app-secret-key:latest \
  --set-env-vars APP_ENV=dev,GCP_PROJECT_ID=$PROJECT_ID,GCS_BUCKET_FILES=$BUCKET,TASKS_BACKEND=inline \
  --timeout 300 --concurrency 40 --max-instances 5 --allow-unauthenticated
# Web
gcloud run deploy tsdc-web --image $IMAGE/web:$TAG \
  --service-account tsdc-web@$PROJECT_ID.iam.gserviceaccount.com \
  --set-env-vars API_BASE_URL=https://tsdc-api-XXXX.a.run.app --allow-unauthenticated
```
`--allow-unauthenticated` makes the service reachable from the internet; the app's own login protects data.
Before pilot, put both services behind an external HTTPS load balancer with Cloud Armor (Phase 8).

## CI/CD identity
Use Workload Identity Federation between GitHub Actions and the `tsdc-deployer` service account
(`roles/run.admin`, `roles/artifactregistry.writer`, `roles/iam.serviceAccountUser` on the runtime SAs).
Never create or download service-account JSON keys.
