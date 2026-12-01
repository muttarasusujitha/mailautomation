# Dataset and resume storage

## Main application database

The services continue to use MongoDB's driver interface through `MONGODB_URL`.
For local development, Docker Compose uses its bundled MongoDB container. For
production, set the GitHub Actions secret `AWS_MONGODB_URL` to the connection
URI of the AWS-hosted Mongo-compatible database. The deploy workflow passes it
to every backend service; if the secret is unset, Compose keeps using the local
MongoDB service.

Keep the database endpoint private and reachable from the EC2 deployment host.
Store the URI only as a deployment secret. Before switching production traffic,
back up the current MongoDB database, restore it into the AWS database, verify
the collections and application behavior, and retain the existing MongoDB
volume until verification succeeds. Amazon DocumentDB requires TLS and its CA
bundle; include the AWS CA bundle in the runtime connection configuration.

## Runtime layout

- `microservices/shared/` is the one source for Python helpers used by backend services. Images copy this package into their runtime image.
- TOC curriculum JSON files are published as one checksummed archive at `s3://$CURRICULUM_S3_BUCKET/$CURRICULUM_S3_KEY`. Both trainer-service and intelligence-service load that archive through `shared.curriculum_catalog`; neither needs a local dataset copy at runtime.
- Original resume files are stored under `s3://$RESUME_S3_BUCKET/$RESUME_S3_PREFIX/<upload-id>/<filename>`. MongoDB keeps extracted profile data and the object key. S3 reads and writes use the AWS credential chain (task role in AWS, profile/SSO locally).
- Client requirement briefs are archived under `s3://$REQUIREMENT_S3_BUCKET/$REQUIREMENT_S3_PREFIX/<requirement-id>/<sha256>.json`. The default prefix is `client-requirements`. The JSON contains the saved client wording and structured scope, including dates, requested deliverables and client-supplied commercial fields when available. MongoDB holds the live requirement, approvals, email delivery state and a separate `requirement_archives` index.
- Each service can override shared configuration in `microservices/services/<service-name>/.env`. Start from that directory's `.env.example`. The root `microservices/.env` remains the shared local infrastructure file.

## Follow a client request through the code

For a read-only walkthrough of the application, start with these entry points.

- [Curriculum loader](../shared/curriculum_catalog.py) reads `toc-datasets/current.zip` from the configured bucket, checks each curriculum document against the manifest, and caches it in the service process. [Domain selection](../services/trainer-service/app/toc_domain_dataset.py) indexes names, aliases, and course durations. The [ToC route](../services/trainer-service/app/routes/toc.py) selects the generation mode and any approved curriculum override. The [dataset generator](../services/trainer-service/app/toc_generation_agent.py) selects and arranges topics for the requested level and duration.
- [Résumé upload](../services/document-service/app/routes/resume.py) writes the original to `resumes/<upload-id>/<filename>` and saves the S3 key, extracted text, and profile in MongoDB. [Trainer portal downloads](../services/trainer-service/app/routes/trainer_portal.py) resolve the stored key and can also read older inline files.
- [Portal intake](../services/core-api/app/routes/client_portal.py) and [inbound email intake](../services/email-service/app/routes/inbox.py) parse the requirement. Both call the [client communication helper](../shared/client_communication.py) for a wording cue from the latest message. For example, a deadline gets a brief time acknowledgment. An explicitly reported family loss gets a condolence. Quoted email history is excluded from this cue.
- [Email draft context](../services/email-service/app/routes/inbox_actions.py) supplies the AI writer with the cue, current requirement facts, and available workflow records. Verified workflow templates and [offline requirement replies](../services/email-service/app/agents/offline_replies.py) can also apply the cue. Requirements, approvals, and delivery status remain in MongoDB.
- The [client reply brief](../services/email-service/app/agents/client_reply_context.py) resolves duration, delivery mode, headcount, deliverables and other facts from the current message, then the current thread, then the linked requirement. It records where each fact came from and filters out clarification questions already answered. Client AI drafts receive only the recipient's exchange from the matched conversation. The writer receives delivery evidence separately from the requested scope.

## Inspect a saved client email draft

For newly generated client drafts, MongoDB stores the following fields together on the matching `client_emails` record.

- `generated_reply.body` contains the client-facing draft. `generated_reply.markdown` contains its subject and formatted text.
- `generated_reply.context_markdown` contains the latest request, resolved facts with their sources, open questions, keyword matches and tone guidance.
- `generated_reply.matched_keywords` is an array of literal vocabulary matches from the latest unquoted message. `generated_reply.communication_signal` records the tone cue. Both fields can be queried directly in MongoDB.

For example, this read-only query shows the most recently updated draft with a condolence cue.

```javascript
db.client_emails.find(
  { "generated_reply.communication_signal": "loss" },
  { _id: 0, email_id: 1, "generated_reply.context_markdown": 1, "generated_reply.markdown": 1 }
).sort({ updated_at: -1 }).limit(1)
```

## Publish Markdown to S3

The [project document publisher](../scripts/publish_project_markdown.py) previews the active checkout's Markdown. Run it with `--apply` to upload under `markdown/project/` with the repository-relative paths. For example, the SonarQube next-steps document uses `markdown/project/docs/legacy/NEXT_STEPS_SONARQUBE.md`. The publisher checks content hashes and skips unchanged objects. Add `--delete-local` to remove the uploaded local Markdown only after each S3 object's contents match its original SHA-256. Files changed during upload are kept locally.

Client email drafts and context notes use `markdown/emails/<MongoDB-record-id>/<revision>/reply.md` and `context.md`. Saving the draft also queues its Markdown in the same MongoDB update. The scheduler uploads queued revisions and existing saved Markdown in batches, indexes completed revisions in `email_markdown_archives`, and retries interrupted uploads. Configure the worker with `MARKDOWN_S3_BUCKET`, `MARKDOWN_S3_PREFIX`, and `S3_REGION`.

## Publish the confirmed DevOps trainer path

The [source curriculum](../curriculum/devops_intermediate_10.json) contains the ten intermediate modules. The [path publisher](../scripts/publish_devops_path.py) merges them into the DevOps catalogue. Use `--archive SOURCE.zip --output PROPOSED.zip` to preview or `--apply` to update S3. The live update backs up and verifies the current object, then checks its ETag before replacing it. Restart services that cache the catalogue after publishing and deploying the path-aware generator.

## Client requirement archive job

The [scheduled archive task](../services/scheduler-service/app/tasks/requirement_archive.py) reads saved requirements from every intake channel, including existing records. Celery Beat schedules a batch of up to 100 records every five minutes. At the end of the collection, the next batch starts a new sweep. Changes between scans are represented by the latest saved brief at scan time.

Set `REQUIREMENT_S3_BUCKET`, `REQUIREMENT_S3_PREFIX` and `S3_REGION` in the worker environment. The worker role needs `s3:PutObject` on that prefix. A completed upload records its bucket, key and SHA-256 in `requirement_archives` against the MongoDB requirement record ID. An unchanged brief reuses the existing object. Changed briefs get separate keys. A failed upload leaves the previous index entry intact and the next sweep retries.

## Publish curriculum updates

Authenticate AWS with permission to read, write, and verify the configured archive, then run from the repository root:

```powershell
python microservices/scripts/publish_curriculum_s3.py --dry-run
python microservices/scripts/publish_curriculum_s3.py --delete-local-after-upload
```

The first command reports missing paths and differing content without changing S3. The second backs up the current archive, adds missing paths without overwriting existing S3 content, and stores an exact, content-addressed snapshot of the local files. It downloads and verifies both S3 archives before removing `datasets_compact` and `reference_curricula` from trainer-service. Do not remove those directories manually before the second command succeeds.

## Move existing resume binaries

New uploads already go to S3. Existing MongoDB resume binaries require one migration pass:

```powershell
python microservices/scripts/migrate_resume_files_to_s3.py
python microservices/scripts/migrate_resume_files_to_s3.py --apply
```

The default is a count-only dry run. `--apply` uploads each legacy file, reads it back and compares its SHA-256, then removes the MongoDB binary only if the record has not changed. Profile fields and extracted resume text remain in MongoDB; S3 owns the original uploaded document.
