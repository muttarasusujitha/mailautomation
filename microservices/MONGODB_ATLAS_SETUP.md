# MongoDB Atlas configuration

The microservices Compose stack uses MongoDB Atlas as its only MongoDB server. It does not start a local MongoDB container. Set `MONGODB_ATLAS_URL` in the local `microservices/.env` for development and as a GitHub Actions repository secret for production. Do not put the URI in source control, logs, screenshots, or chat.

## Atlas preparation

1. Create an Atlas database user for the application. Grant `readWrite` only to the databases the app uses (`trainersync` and `trainersync_auth` by default, plus any database names explicitly configured in GitHub Actions variables). Do not use an Atlas organization or project administrator as the application user.
2. Add the development machine's outbound IP to the Atlas network access list. Add the production EC2 host's stable outbound IP as well. Avoid `0.0.0.0/0` for production.
3. Copy the Atlas driver's `mongodb+srv://` connection string, replace its username/password and database options as Atlas instructs, and store it as `MONGODB_ATLAS_URL`.

## Local Compose

Add this to `microservices/.env`:

```dotenv
MONGODB_ATLAS_URL=mongodb+srv://<app-user>:<url-encoded-password>@<cluster>.mongodb.net/?retryWrites=true&w=majority
MONGODB_DB_NAME=trainersync
AUTH_MONGODB_DB_NAME=trainersync_auth
```

Then start the stack with `docker compose up -d` from `microservices`. Compose fails before startup if the Atlas URL is missing. Services share the Atlas cluster and use the configured database names; the auth service falls back to the shared Atlas URL if an auth-specific URL is not set.

## Production deployment

In GitHub repository settings, add the Actions secret `MONGODB_ATLAS_URL`. The deploy workflow accepts only an Atlas `mongodb+srv://` URI under `*.mongodb.net`, then writes the secret into the EC2 runtime `.env` with restrictive file permissions. Keep database names in Actions variables, not in the URI.

Before the first deployment that points production at Atlas, back up the current database and migrate its existing application collections to Atlas. The deployment changes where services connect; it does not copy local MongoDB data. Keep the old MongoDB volume until Atlas data and application behavior have been verified. Never run `docker compose down -v` during this change. Only after verifying document counts and critical application flows, set the Actions repository variable `MONGODB_ATLAS_MIGRATION_VERIFIED=true`; Stage 4 fails closed until this is set.

The workflow cannot verify Atlas credentials, IP allowlisting, or data migration from GitHub Actions configuration alone. A deployment will fail if Atlas rejects the connection; the old database volume remains untouched for recovery.
