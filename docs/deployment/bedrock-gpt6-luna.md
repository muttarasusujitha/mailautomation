# GPT-6 Luna for ToC and email generation

The trainer and email services can call GPT-6 Luna with the AWS SDK and the EC2
instance profile. No OpenAI API key or Bedrock bearer key is needed. From
`eu-north-1`, GPT-6 Luna is available only through its global cross-Region
inference profile, so prompts may be routed outside the EU.

## Runtime IAM policy

Attach this narrowly scoped policy to the EC2 runtime role
`TrainerSyncRunnerRuntimeRole` in account `356794254063`. Global cross-Region
invocation requires permission for the regional profile, the model in the
requesting Region, and the global model ARN. The default Bedrock project is also
included per the GPT-6 Luna model-card requirements.

```json
{
  "Version": "2012-10-17",
  "Statement": [
    {
      "Sid": "InvokeGpt6LunaGlobalProfile",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:eu-north-1:356794254063:inference-profile/global.openai.gpt-6-luna",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "eu-north-1"
        }
      }
    },
    {
      "Sid": "InvokeGpt6LunaSourceRegionModel",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:eu-north-1::foundation-model/openai.gpt-6-luna",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "eu-north-1",
          "bedrock:InferenceProfileArn": "arn:aws:bedrock:eu-north-1:356794254063:inference-profile/global.openai.gpt-6-luna"
        }
      }
    },
    {
      "Sid": "InvokeGpt6LunaGlobalModel",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:::foundation-model/openai.gpt-6-luna",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "unspecified",
          "bedrock:InferenceProfileArn": "arn:aws:bedrock:eu-north-1:356794254063:inference-profile/global.openai.gpt-6-luna"
        }
      }
    },
    {
      "Sid": "InvokeGpt6LunaDefaultProject",
      "Effect": "Allow",
      "Action": "bedrock:InvokeModel",
      "Resource": "arn:aws:bedrock:eu-north-1:356794254063:project/default",
      "Condition": {
        "StringEquals": {
          "aws:RequestedRegion": "eu-north-1"
        }
      }
    }
  ]
}
```

## Select it for the application

The deploy workflow accepts these GitHub Actions repository variables:

- `TRAINER_SERVICE_AI_PROVIDER=bedrock`
- `EMAIL_SERVICE_AI_PROVIDER=bedrock`
- `BEDROCK_MODEL_ID=global.openai.gpt-6-luna`

The service-specific variables keep the intelligence-service assistant on its
current provider. ToC and email requests use the instance role and the selected
Bedrock model. Set both provider variables only after attaching the IAM policy;
otherwise model calls will return `AccessDeniedException`.

GPT-6 Luna's current Standard Global cross-Region rates are $0.10 per million
input tokens and $0.50 per million output tokens for prompts up to 272,000 input
tokens. AWS applies eligible account credits automatically; excess usage is
billable. See the [GPT-6 Luna model card](https://docs.aws.amazon.com/bedrock/latest/userguide/model-card-openai-gpt-6-luna.html)
and [Global cross-Region inference permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/global-cross-region-inference.html).
