# AWS access for GitHub Actions deployment

The EC2 deployment job needs temporary AWS credentials to verify the curriculum
archive in S3. It accepts GitHub OIDC credentials through the
`AWS_DEPLOY_ROLE_ARN` repository variable. The variable contains a role ARN, not
a key or password.

## Configure the AWS role

In AWS account `356794254063`, create or reuse the GitHub Actions OIDC provider
with issuer `https://token.actions.githubusercontent.com` and audience
`sts.amazonaws.com`. Give the role this trust policy, replacing the account ID
only if the deployment moves to another AWS account:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Principal": {
        "Federated": "arn:aws:iam::356794254063:oidc-provider/token.actions.githubusercontent.com"
      },
      "Action": "sts:AssumeRoleWithWebIdentity",
      "Condition": {
        "StringEquals": {
          "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
          "token.actions.githubusercontent.com:sub": "repo:muttarasusujitha/mailautomation:ref:refs/heads/main"
        }
      }
    }
  ]
}
```

Attach this least-privilege policy for the deployment workflow. The curriculum
publisher reads the current archive, writes content-addressed snapshots and
backups, then writes and verifies the current archive:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": ["s3:GetObject", "s3:PutObject"],
      "Resource": "arn:aws:s3:::trainersync-prod-storage-356794254063-ap-southeast-2-an/toc-datasets/*"
    }
  ]
}
```

The role already present in this account is
`arn:aws:iam::356794254063:role/TrainerSyncGitHubDeployRole`. Set that value as
the repository variable `AWS_DEPLOY_ROLE_ARN` in GitHub Settings > Secrets and
variables > Actions > Variables. The workflow checks that the assumed role
resolves to account `356794254063` and uses S3 in `ap-southeast-2`.

The deployed application also needs AWS credentials at runtime to read and
write its S3 prefixes. The runtime role currently attached to the EC2 host is
`arn:aws:iam::356794254063:role/TrainerSyncRunnerRuntimeRole`. Its S3 policy
must include the prefixes and actions in
[`TrainerSyncRuntimeS3Access.policy.json`](../../infra/aws/TrainerSyncRuntimeS3Access.policy.json).
The GitHub OIDC role is only for the workflow; it does not provide credentials
to the application containers.
