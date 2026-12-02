# AWS access for GitHub Actions deployment

The EC2 deployment job needs temporary AWS credentials to verify the curriculum
archive in S3. It accepts GitHub OIDC credentials through the
`AWS_DEPLOY_ROLE_ARN` repository variable. The variable contains a role ARN, not
a key or password.

## Configure the AWS role

In AWS account `856114195130`, create or reuse the GitHub Actions OIDC provider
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
        "Federated": "arn:aws:iam::856114195130:oidc-provider/token.actions.githubusercontent.com"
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

Attach this least-privilege policy for the deploy-time S3 check:

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Effect": "Allow",
      "Action": "s3:GetObject",
      "Resource": "arn:aws:s3:::trainersync-toc-datasets-856114195130-eu-north-1/toc-datasets/current.zip"
    }
  ]
}
```

Then add the role ARN as the repository variable `AWS_DEPLOY_ROLE_ARN` in
GitHub Settings > Secrets and variables > Actions > Variables. The workflow
checks that the assumed role resolves to account `856114195130`.

The deployed application also needs AWS credentials at runtime to read and
write its S3 prefixes. Give the EC2 host an instance profile scoped to the
curriculum, `resumes/`, `client-requirements/`, and `markdown/` object prefixes.
The GitHub OIDC role is only for the workflow; it does not provide credentials
to the application containers.
