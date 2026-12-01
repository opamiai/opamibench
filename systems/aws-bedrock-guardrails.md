# AWS Bedrock Guardrails

This page states how the shipped predictions in `predictions/aws-bedrock-guardrails.jsonl` were made. There is no adapter for this system, because it needs a guardrail in your own AWS account.

## What was run

- Service: Amazon Bedrock Guardrails, through the `ApplyGuardrail` API (runtime), region `us-east-1`. No model was called. Only the guardrail ran.
- Guardrail: one guardrail with only the sensitive information filter turned on. Every PII entity type has the action `ANONYMIZE` (mask). There are no regex patterns, content filters, denied topics, word filters or contextual grounding checks. The blocked-message texts were left as placeholders and never shown, because `ANONYMIZE` does not block.
- Guardrail version: `DRAFT`.
- Run date: 15 November 2026, in two passes on the same day with the same settings. The second pass covered the documents the first had not yet requested.
- No tuning: the settings were fixed before scoring, as for every other system.

## Entity types

All 31 PII entity types were turned on:

ADDRESS, AGE, AWS_ACCESS_KEY, AWS_SECRET_KEY, CA_HEALTH_NUMBER, CA_SOCIAL_INSURANCE_NUMBER, CREDIT_DEBIT_CARD_CVV, CREDIT_DEBIT_CARD_EXPIRY, CREDIT_DEBIT_CARD_NUMBER, DRIVER_ID, EMAIL, INTERNATIONAL_BANK_ACCOUNT_NUMBER, IP_ADDRESS, LICENSE_PLATE, MAC_ADDRESS, NAME, PASSWORD, PHONE, PIN, SWIFT_CODE, UK_NATIONAL_HEALTH_SERVICE_NUMBER, UK_NATIONAL_INSURANCE_NUMBER, UK_UNIQUE_TAXPAYER_REFERENCE_NUMBER, URL, USERNAME, US_BANK_ACCOUNT_NUMBER, US_BANK_ROUTING_NUMBER, US_INDIVIDUAL_TAX_IDENTIFICATION_NUMBER, US_PASSPORT_NUMBER, US_SOCIAL_SECURITY_NUMBER, VEHICLE_IDENTIFICATION_NUMBER.

The filter has no organisation type and no date type.

## Thresholds

None. The filter has no confidence or strength setting, so none was set.

## Request options

- `guardrailVersion` is `DRAFT`.
- `source` is `OUTPUT`. In our tests with this guardrail, `source` set to `INPUT` returned no detections, while `OUTPUT` masked the same text. This is not a claim about the service in general. If you repeat the run with `INPUT`, you may get empty results.

## Text sent

Each document was sent as it is, whole, in one request. No document was split. The API takes no language setting, so none was given.

## Spans

The API returns the masked text with `{TYPE}` tokens and the matched strings, not character offsets. We lined the masked text up with the input text and checked each span against the reported match string. Spans are code-point offsets, like every other file in `predictions/`. A document that could not be lined up got no result. We did not guess its spans with a string search.

## Coverage

1,557 of 1,558 documents have a result. The one without is left out of the scores. Its line in `predictions/aws-bedrock-guardrails.jsonl` is marked `skipped`: search the file for that word.

## Why there is no adapter

`ApplyGuardrail` needs a guardrail created in the caller's own AWS account, so we cannot ship anything that runs without that account.

## Repeat the run

1. Create a guardrail in your account with the filter below (`sensitiveInformationPolicyConfig` of the `CreateGuardrail` request).
2. Call `ApplyGuardrail` with version `DRAFT` and `source` `OUTPUT`, one text item per document.
3. Write the spans in the format described in "Your own tool" in the [README](../README.md).
4. Score the result as for any other system.

```json
{
  "sensitiveInformationPolicyConfig": {
    "piiEntitiesConfig": [
      {"type": "ADDRESS", "action": "ANONYMIZE"},
      {"type": "AGE", "action": "ANONYMIZE"},
      {"type": "...", "action": "ANONYMIZE"}
    ]
  }
}
```

Repeat the `piiEntitiesConfig` entry for each of the 31 types above. The `ApplyGuardrail` call:

```json
{
  "guardrailVersion": "DRAFT",
  "source": "OUTPUT",
  "content": [{"text": {"text": "<the document text>"}}]
}
```

Here `guardrailIdentifier` is the id of your own guardrail.
