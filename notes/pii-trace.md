# PII-TRACE: Opami Protect and the tools we ran

We used the 500 conversations the makers released (2,250 user messages). The paper's full test split is not public, so the makers' own figures below come from their run on that larger split and our figures come from the released 500. The two are not the same data.

Our run, 10 and 11 December 2026, mask-span counting as in the README. Opami Protect hid 85.1% of the labelled details and missed 396 of 2,653. It hid none of the 222 addresses and missed 78 of 218 phone numbers. Its precision is 78.7%.

| System | Fully hidden | Missed | Precision (mask spans) | Set's own score | Run by |
|---|---:|---:|---:|---|---|
| Opami Protect (protect-v1) | 85.1% | 396 of 2,653 | 78.7% | not computed | our run |
| GLiNER multi-PII (urchade) | 83.0% | 450 | 24.9% | not computed | our run |
| bards.ai EU PII v3 | 71.8% | 749 | 98.8% | not computed | our run |
| Presidio, ORG kept | 65.9% | 905 | 94.2% | not computed | our run |
| Presidio | 61.9% | 1,011 | 96.4% | not computed | our run |
| NuNER Zero | 52.3% | 1,265 | 42.4% | not computed | our run |

The makers' run, from their paper (https://arxiv.org/abs/2609.22200). Precision there counts characters, so it is not the same as ours:

| System | Fully hidden | Missed | Precision (characters) | Set's own score (character F1) | Run by |
|---|---:|---:|---:|---|---|
| PII-Tracer (0.6B) | not reported | not reported | 50.7% | 0.629 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| Claude Sonnet 5 | not reported | not reported | 53.6% | 0.567 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| GPT-5.6-sol | not reported | not reported | 55.5% | 0.611 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| Claude Opus 4.8 | not reported | not reported | 50.2% | 0.528 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| GPT-5.4 | not reported | not reported | 46.6% | 0.512 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| OpenAI Privacy Filter (1.5B) | not reported | not reported | 35.8% | 0.492 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| GLiNER-PII (zero-shot) | not reported | not reported | 26.1% | 0.392 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| GLiNER2-PII | not reported | not reported | 21.1% | 0.292 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| OpenMed PII (434M) | not reported | not reported | 14.5% | 0.251 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| OpenMed PII (44M) | not reported | not reported | 13.6% | 0.236 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| Piiranha v1 | not reported | not reported | 16.1% | 0.209 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |
| Presidio (rule/NER) | not reported | not reported | 4.5% | 0.086 | [PII-TRACE authors](https://arxiv.org/abs/2609.22200) |

These are aggregates only. Our raw outputs for this set are kept local. The counts per type are in `results/public-breakdown.json`; the makers' figures are in `results/public-reported.json`.
