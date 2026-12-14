<h1><img src="assets/opamibench-logo.png" alt="OpamiBench" width="360"></h1>

How much private and sensitive data does a redaction tool miss? OpamiBench lets you count it yourself.

The official OpamiBench website, with the results, the method and the data: **[bench.opami.ai](https://bench.opami.ai)**.

This repository holds the test data, the scorer, the settings of each tool we ran, and the raw output of every run. Clone it and you can score our published run on your laptop in about ten seconds, and the court sets score without their texts. You can also run any tool again, ours included, and see whether you get our numbers.

We built OpamiBench to test Opami Protect, our own privacy model. Opami Protect does not catch everything. On this data it misses 8.3% of the private details, and the other tools we ran miss between 13.8% and 69.1%. Check us.

## The results

OpamiBench Multi: 1,558 documents in 9 sets and 39 languages, with 36,595 labelled private details. The 17 systems in the first table read all 1,558 documents. We ran them in November and December 2026. This is our own run: no outside maintainer has published an entry yet.

| System | Fully hidden | Any overlap | Character precision | False-positive characters per 1,000 |
|---|---:|---:|---:|---:|
| Opami Protect (protect-v1) | 91.7% | 96.6% | 81.4% | 45.6 |
| PIIX-560m (recall=8) | 86.2% | 90.5% | 57.8% | 136.8 |
| Fastino GLiNER2-PII | 68.1% | 74.5% | 56.6% | 113.5 |
| GLiNER multi-PII (urchade) | 68.0% | 72.5% | 46.3% | 170.5 |
| PIIX-560m (default) | 65.9% | 72.8% | 77.4% | 42.6 |
| Perplexity pplx-pii-masking | 59.5% | 62.5% | 92.2% | 10.2 |
| Protegrity-PII | 54.5% | 64.5% | 86.6% | 19.0 |
| bards.ai EU PII v1 | 53.7% | 63.9% | 78.6% | 33.5 |
| bards.ai EU PII v3 | 47.1% | 56.5% | 84.6% | 18.4 |
| Google Cloud DLP | 40.5% | 47.2% | 76.2% | 28.0 |
| Knowledgator GLiNER-PII large | 39.4% | 42.8% | 80.9% | 18.5 |
| NuNER Zero | 36.9% | 68.1% | 51.5% | 123.5 |
| Presidio, ORG kept | 36.4% | 45.0% | 59.5% | 56.4 |
| OpenAI Privacy Filter | 36.1% | 38.0% | 87.5% | 11.3 |
| OpenMed SuperClinical Large | 35.3% | 55.3% | 82.5% | 20.0 |
| Presidio | 31.4% | 38.7% | 72.3% | 26.0 |
| OpenMed privacy-filter multilingual | 30.9% | 44.7% | 86.8% | 12.0 |

Fully hidden and any overlap cover all 1,558 documents. Character precision and false positives cover 1,430: the 128 documents of `ai4p128` label only some of their private details, so a masked character outside the labels may still be private, and we leave that set out of both.

Three cloud services returned no result for some documents, mostly in languages they do not support. We compare each one with Opami Protect on the documents it did return. These are also figures from our own run, and no outside maintainer has published an entry yet.

| Documents | System | Fully hidden | Any overlap | Character precision | False-positive characters per 1,000 |
|---|---|---:|---:|---:|---:|
| 1,557 returned by AWS Bedrock Guardrails | AWS Bedrock Guardrails | 31.9% | 34.9% | 92.1% | 5.4 |
| | Opami Protect | 91.7% | 96.6% | 81.3% | 45.7 |
| 1,486 returned by Azure AI Language | Azure AI Language | 48.7% | 56.5% | 59.8% | 70.3 |
| | Opami Protect | 91.6% | 96.6% | 80.7% | 46.3 |
| 486 returned by AWS Comprehend (English and Spanish only) | AWS Comprehend | 47.3% | 61.2% | 81.6% | 10.4 |
| | Opami Protect | 81.4% | 91.7% | 59.9% | 57.9 |

Opami Protect masks more text by mistake than the most cautious tools: 45.6 false-positive characters per 1,000 against 5.4 for Bedrock Guardrails. Its precision is lowest on the court judgments (61.3% on `legal128`, 50.9% on `echr_judgments_120`). Every number per set and per language group is in [`results/published.json`](results/published.json), with the raw counts behind it. The figures on the public test sets are in [`results/public-sets.json`](results/public-sets.json), each with its source and date. `results/published.json` stays exactly what rescoring `predictions/*.jsonl` gives.

### OpamiBench EN

The 119 English documents of the general sets (`gen_en_es_fr_pt_230`, `gen_en_es_fr_pt_96`, `ai4p128` and `clean16`; the court judgments are left out). Every tool returned all 119. This is our own run, and no outside maintainer has published an entry yet.

| System | Fully hidden | Any overlap | Character precision | False-positive characters per 1,000 |
|---|---:|---:|---:|---:|
| Opami Protect (protect-v1) | 98.0% | 99.2% | 98.1% | 6.9 |
| PIIX-560m (recall=8) | 86.2% | 89.5% | 86.2% | 48.2 |
| GLiNER multi-PII (urchade) | 82.0% | 84.3% | 76.2% | 87.7 |
| Fastino GLiNER2-PII | 80.2% | 82.3% | 91.6% | 25.1 |
| PIIX-560m (default) | 77.6% | 82.0% | 94.0% | 17.7 |
| Perplexity pplx-pii-masking | 72.2% | 74.0% | 97.6% | 5.7 |
| Protegrity-PII | 70.2% | 76.0% | 99.4% | 1.5 |
| bards.ai EU PII v3 | 63.6% | 67.9% | 98.7% | 2.6 |
| bards.ai EU PII v1 | 61.7% | 72.4% | 97.4% | 6.2 |
| OpenMed SuperClinical Large | 60.0% | 71.0% | 92.7% | 17.1 |
| Azure AI Language | 58.5% | 64.3% | 90.3% | 20.8 |
| Presidio, ORG kept | 57.7% | 65.2% | 90.8% | 20.5 |
| Google Cloud DLP | 57.4% | 62.5% | 94.0% | 12.1 |
| AWS Comprehend | 56.6% | 60.8% | 98.7% | 2.4 |
| OpenAI Privacy Filter | 53.8% | 54.3% | 97.6% | 4.0 |
| Knowledgator GLiNER-PII large | 51.9% | 57.0% | 96.4% | 6.4 |
| NuNER Zero | 50.3% | 80.4% | 78.0% | 69.7 |
| Presidio | 48.7% | 55.2% | 96.0% | 6.5 |
| AWS Bedrock Guardrails | 48.6% | 50.8% | 98.6% | 2.2 |
| OpenMed privacy-filter multilingual | 48.2% | 66.5% | 99.0% | 1.9 |

Precision and false positives here cover the 87 documents outside `ai4p128`.

### PIIX-560m and bards.ai EU PII v3

We ran PIIX-560m (Tracer) and bards.ai EU PII v3 on 4 December 2026. For both we downloaded only the weights, the config and the tokenizer at a pinned revision, and decoded the model output with our own code, following the method on each model card and in the makers' inference code (Apache 2.0, credited in [`NOTICE`](NOTICE)). We did not run the Python files in either model repository.

- **PIIX-560m** has two rows from the same model: its default setting (`recall=0`) and its most cautious one (`recall=8`). It ran through our own wrapper, without Tracer's regex layer for card numbers, IBANs and API keys, so it may do a little better on those than shown here. Its training data is not published, so we cannot say whether it saw data close to any set here.
- **Where PIIX does well.** On classic PII it is close to Opami Protect or ahead. On Tonic PrivacyBench it fully hides 97.1% at its default setting and 99.0% at recall=8 (Opami Protect 98.2%). On PII Arena at recall=8 it fully hides 98.5% of `pii-arena-en` and 97.5% of `pii-arena-multi`, more than any other tool we ran, Opami Protect included (97.7% and 94.9%), at lower character precision (40.1% and 41.0%, against 52.9% and 49.8%). On `redact` at recall=8 it fully hides 96.8%, also more than any other tool we ran (Opami Protect 95.1%), at lower mask-span precision (45.5% against 47.9%). Most of its gap on OpamiBench is in details outside classic PII, such as times, events, employment details, legal matters and products.
- **bards.ai EU PII v3** is the current version of the bards.ai model. It ran through our own word-level decoder, not the `pii_detector.py` in its repository. The v1 row (revision `0e72e19f`, the maker's quantized ONNX file) stays. The v3 model card lists AI4Privacy's openpii-1m among its training data. `ai4p128` comes from another AI4Privacy dataset, which may explain its 97.8% fully hidden there.

The figures on the public test sets for all three are in [`results/public-sets.json`](results/public-sets.json). Their `redact` outputs were made on 5 December 2026 with the adapters in this repository.

### Protegrity-PII and its 7 languages

Protegrity-PII reads 7 languages (English, Spanish, Portuguese, German, French, Italian, Dutch). On the 790 documents in those languages, and on the 542 of them outside the court sets (our own run, as above):

| Documents | System | Fully hidden | Any overlap | Character precision | False-positive characters per 1,000 |
|---|---|---:|---:|---:|---:|
| 790 in its 7 languages | Protegrity-PII | 57.8% | 68.2% | 75.9% | 23.8 |
| | Opami Protect | 86.4% | 94.1% | 68.2% | 53.5 |
| 542 in its 7 languages, court sets left out | Protegrity-PII | 64.0% | 71.9% | 98.7% | 2.9 |
| | Opami Protect | 97.7% | 99.3% | 96.4% | 13.4 |

Protegrity-PII, © Protegrity. We ran revision 4a19abe5 on 2 December 2026 under its licence, which allows non-commercial use including benchmarking with this credit. This repository ships its outputs, not the model. The output files `predictions/protegrity.jsonl` and `predictions/public/<set-id>/protegrity.jsonl` are not under CC BY 4.0; they stay under that model licence (see [Licences](#licences)).

### What each number means

- **Fully hidden:** the share of labelled private details where every character was masked. A name with its last letter showing counts as a miss. This is the number we lead with, because a partly hidden detail can still identify someone.
- **Any overlap:** the share of labelled details where at least one character was masked.
- **Character precision:** of all the characters a tool masked, the share that were labelled private. Not counted on `ai4p128`, whose labels are partial.
- **False-positive characters per 1,000:** characters masked that did not need masking, per 1,000 characters of text. Not counted on `ai4p128` either.
- **Clean-document false-positive rate** (in the JSON): the share of the 7 documents with no private data where the tool masked something anyway.

Types do not count. A phone number masked as an address is hidden. The scorer merges overlapping predictions first, so a tool gains nothing by predicting the same span twice. A document a tool skipped is left out and counted. It is never scored as if the tool had found nothing, and the pooled score of a system with skipped documents is marked partial.

## Other people's benchmarks

We also ran Opami Protect on test sets made by other people, with the same counting rule as above (a detail is hidden when one merged mask span covers it). Both sets here are English only. Where Opami Protect does worst:

- **PII-TRACE:** it hid none of the 222 addresses and missed 78 of 218 phone numbers. Overall it missed 396 of 2,653 labelled details. Its precision is 78.7%, below Presidio (96.4%) and bards.ai EU PII v3 (98.8%).
- **SPY:** it missed 1,628 of 7,819 phone numbers (79.2% hidden) and 435 of 8,739 names. Only 22.2% of its mask spans fall on labelled details, lower than Presidio (30.7%).

The same counts per language and per ID type, for every system we ran, are in [`results/public-breakdown.json`](results/public-breakdown.json) and on the language and ID-type page at [bench.opami.ai](https://bench.opami.ai). The makers' figures are in [`results/public-reported.json`](results/public-reported.json). Our rows are from `results/public-sets.json`.

The figures for PII-TRACE and SPY are aggregates only. Our raw outputs for them are kept local. PIIBench is not reported yet.

Precision means different things in the two kinds of rows. Ours counts mask spans; the makers' PII-TRACE figure counts characters. Do not compare them across rows. The makers' runs are their own, with their settings, and we did not rerun them.

### PII-TRACE ([Perplexity AI](https://huggingface.co/datasets/perplexity-ai/PII-TRACE), 500 conversations, 2,250 messages)

Our run, 10 and 11 December 2026:

| System | Fully hidden | Missed | Precision (mask spans) | Set's own score | Run by |
|---|---:|---:|---:|---|---|
| Opami Protect (protect-v1) | 85.1% | 396 of 2,653 | 78.7% | not computed | our run |
| GLiNER multi-PII (urchade) | 83.0% | 450 | 24.9% | not computed | our run |
| bards.ai EU PII v3 | 71.8% | 749 | 98.8% | not computed | our run |
| Presidio, ORG kept | 65.9% | 905 | 94.2% | not computed | our run |
| Presidio | 61.9% | 1,011 | 96.4% | not computed | our run |
| NuNER Zero | 52.3% | 1,265 | 42.4% | not computed | our run |

The makers' run (character precision, and character F1, which is the set's own score), from [their paper](https://arxiv.org/abs/2609.22200). They report no fully hidden or missed counts:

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

A short note is in [`notes/pii-trace.md`](notes/pii-trace.md).

### SPY ([Savkin, Ionov and Konovalov](https://huggingface.co/datasets/mks-logic/SPY), 8,688 documents)

| System | Fully hidden | Missed | Precision (mask spans) | Set's own score (name F1, legal / medical) | Run by |
|---|---:|---:|---:|---|---|
| Opami Protect (protect-v1) | 95.9% | 2,391 of 58,794 | 22.2% | not computed | our run |
| Presidio | 61.9% | 22,402 | 30.7% | not computed | our run |
| Presidio, ORG kept | 63.2% | 21,649 | 29.5% | not computed | our run |
| DeBERTa | not reported | not reported | not reported | 90.2 / 87.8 | [SPY authors](https://aclanthology.org/2025.naacl-srw.23) |
| Llama-3 | not reported | not reported | not reported | 66.7 / 67.6 | [SPY authors](https://aclanthology.org/2025.naacl-srw.23) |
| Presidio | not reported | not reported | not reported | 29.2 / 28.2 | [SPY authors](https://aclanthology.org/2025.naacl-srw.23) |

The authors report F1 for other types too (email, username, URL, ID, phone, address) in [their paper](https://aclanthology.org/2025.naacl-srw.23); all of them are in `results/public-reported.json`. They did not run Opami Protect, and our run gives no F1, so the last column cannot be compared across the two kinds of rows.

## Score the published run yourself

You need Python 3.10 or later. The scorer uses only the standard library.

```bash
git clone https://github.com/opamiai/opamibench
cd opamibench
python -m opamibench score predictions/*.jsonl
python -m unittest discover tests   # works offline too; checks data/ against SHA256SUMS and that rescoring predictions/*.jsonl gives results/published.json
```

Scoring and the tests work offline in about ten seconds on all nine sets. The court texts are only needed to read them or to run a tool again (see [The data](#the-data)).

Score OpamiBench EN:

```bash
python -m opamibench score predictions/*.jsonl --sets gen_en_es_fr_pt_230 gen_en_es_fr_pt_96 ai4p128 clean16 --lang en
```

Compare two tools on the same documents:

```bash
python -m opamibench score predictions/opami-protect.jsonl predictions/aws-comprehend.jsonl \
  --same-docs-as predictions/aws-comprehend.jsonl
```

## Run a tool again

`python -m opamibench run <system> -o <file>` runs one system over the data and writes its predictions. It appends as it goes, so an interrupted run picks up where it stopped. Add `--sets` or `--limit` for a quick test. For the two court sets, `legal128` and `echr_judgments_120`, run `python -m opamibench fetch-court` first.

| System | Install | You also need |
|---|---|---|
| `presidio`, `presidio-org` | `pip install -e ".[presidio]"` and the spaCy models below | |
| `urchade`, `nuner`, `knowledgator` | `pip install -e ".[gliner]"` | |
| `fastino` | `pip install -e ".[gliner2]"` | |
| `pplx`, `superclinical`, `openmed` | `pip install -e ".[hf]"` | |
| `protegrity` | `pip install -e ".[hf]"` | A Hugging Face token (`HF_TOKEN`) for an account that accepted the Protegrity-PII licence (gated repo) |
| `bardsai` | `pip install -e ".[onnx]"` | |
| `bardsai-v3`, `piix-560m`, `piix-560m-r8` | `pip install -e ".[hf]"` | A 1.2 GB download for `bardsai-v3` and 2.2 GB for PIIX-560m |
| `openai-privacy-filter` | `pip install -e ".[hf]"` and `pip install "opf @ git+https://github.com/openai/privacy-filter@f7f00ca7fb869683eb732c010299d901457f19c3"` | |
| `google-dlp` | `pip install -e ".[google]"` | `GOOGLE_CLOUD_PROJECT`, application-default credentials |
| `azure-ai-language` | nothing | `AZURE_LANGUAGE_ENDPOINT`, `AZURE_LANGUAGE_KEY`; `AZURE_LANGUAGE_ENDPOINT` must be https (http only for localhost or 127.0.0.1). Redirects are not followed |
| `aws-comprehend` | `pip install -e ".[aws]"` | AWS credentials and a region |
| `opami-protect` | nothing | `OPAMI_API_KEY`; `OPAMI_API_URL` defaults to `https://api-protect.opami.ai` and must be https (http only for localhost or 127.0.0.1); `OPAMI_MODEL` defaults to `protect-v1`. Redirects are not followed |

spaCy models for Presidio: `python -m spacy download en_core_web_lg` and the same for `es_core_news_lg`, `fr_core_news_lg`, `pt_core_news_lg` and `xx_ent_wiki_sm`.

```bash
python -m opamibench run presidio -o runs/presidio.jsonl
python -m opamibench score runs/presidio.jsonl predictions/presidio.jsonl
```

The settings for each system are in [`opamibench/systems.json`](opamibench/systems.json): the exact model revision, the labels we asked for, the threshold and the request options. We used each tool as its makers ship it, with every label it offers and no tuning on this data. The open models read the text in pieces of up to 600 characters, cut at a line break or a space, as in the PII Arena runner. PIIX-560m (`piix-560m`, `piix-560m-r8`) and bards.ai EU PII v3 (`bardsai-v3`) are an exception to "as its makers ship it": they ran through our own decoder, not the makers' code. PIIX-560m ran without Tracer's regex layer and without its type filter, and bards.ai v3 without the `pii_detector.py` in its repository. They kept every label, with no tuning, and read the whole document in overlapping windows of 512 tokens (128 shared), not in 600-character pieces. Their adapters check the SHA-256 of the weights before loading them. Expect small differences on another machine or with other library versions. The versions we used are in [`requirements-run.txt`](requirements-run.txt). The adapter for AWS Bedrock Guardrails is not in this repository, because it needs a guardrail set up in your account. Its outputs are shipped. The settings we used are in [`systems/aws-bedrock-guardrails.md`](systems/aws-bedrock-guardrails.md). NVIDIA GLiNER-PII has not been run on OpamiBench yet.

`pplx` runs Python code that ships with the model (`trust_remote_code=True` in transformers). The adapter does this only for the revision in `opamibench/systems.json`, and it stops with a message if that revision or the repo is changed. No other system runs code from a model repo.

The `gliner`, `gliner2` and `onnx` extras pin transformers 4.57.6, which is affected by CVE-2026-4372 (a crafted `config.json`, transformers below 5.3.0, needs the optional `kernels` package). It is safe here because `kernels` is not installed and every model is pinned to a full commit whose config files were checked and contain neither `_attn_implementation_internal` nor `auto_map`; do not install `kernels` alongside these extras or switch to other revisions.

### Your own tool

Write a function that takes the text and its language code and returns code-point spans:

```python
# mytool.py
from opamibench import Unsupported

def predict(text, lang):
    if lang not in ('en', 'de'):
        raise Unsupported(f'language {lang}')   # skipped and counted, not scored as empty
    return [[start, end] for start, end in my_detector(text)]
```

```bash
PYTHONPATH=. python -m opamibench run mytool:predict -o runs/mytool.jsonl
python -m opamibench score runs/mytool.jsonl
```

Any other way of producing `{"set", "id", "spans": [[start, end], ...]}` lines works too. Offsets are Python string indexes: Unicode code points, end excluded.

## Run the public test sets

This repository holds no copy of these sets. You download each one from its maker, then point `--data` at the folder that holds the downloads. Each set has its own subfolder.

The commands below use `$DATA` for that folder. Set it once, from the root of this repository:

```bash
DATA=$PWD/downloads                      # the folder you will pass as --data
```

| Set id | Maker and download | Access | Rows | Folder under `--data` |
|---|---|---|---:|---|
| `pii-arena-en` | [PII Arena](https://github.com/Quakeer444/pii-arena) by Quakeer444, GitHub, commit `1aa2c3f` | open | 7,824 | `pii-arena` |
| `pii-arena-multi` | the same repository and commit | the `redact-multi` part comes from REDACT, which needs an access request to its maker on Hugging Face ([`guneeshv/REDACT-PII-Benchmark`](https://huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark), revision `1d7fef6`) | 4,000 | `pii-arena` |
| `redact` | [REDACT PII Benchmark](https://huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark) (`guneeshv/REDACT-PII-Benchmark`), Hugging Face, revision `1d7fef6` | needs an access request to its maker on Hugging Face | 1,000 | `redact` |
| `tonic-privacybench` | [Tonic PrivacyBench v2.5](https://huggingface.co/datasets/TonicAI/Privacy-Bench) by Tonic.ai (`TonicAI/Privacy-Bench`), Hugging Face, revision `a79d9e80c5ee68f5dd79da8452e5eb1e1ba97a1e` | open, no access request | 5,854 | `tonic-privacybench` |
| `pii-trace` | [PII-TRACE](https://huggingface.co/datasets/perplexity-ai/PII-TRACE) by Perplexity AI (`perplexity-ai/PII-TRACE`), Hugging Face, revision `1c3eb67bbd43e8571b4433a9d3d76271f9970eb9` | open, no access request | 2,250 | `pii-trace` |
| `spy` | [SPY](https://huggingface.co/datasets/mks-logic/SPY) by Savkin, Ionov and Konovalov (`mks-logic/SPY`), Hugging Face, revision `093be5a0235c9e15bc1c364f10ac48b9563de34c` | open, generated on your machine with SPY's own script | 8,688 | `spy` |
| `piibench` | [PIIBench](https://huggingface.co/datasets/Pritesh-2711/pii-bench) by Pritesh Jha (`Pritesh-2711/pii-bench`, arXiv 2604.15776), Hugging Face, revision `713f76a486e83c498ab173076abc9cca63918ae3` | open, no access request | 13,874 | `piibench` |

The two PII Arena sets use the same `pii-arena/` folder. `pii-arena-en` is seven parts and `pii-arena-multi` is four.

### Download REDACT

Request access on the dataset page and accept its terms. Then download the 1,000-row sample at the pinned revision into the `redact` folder:

```bash
huggingface-cli download guneeshv/REDACT-PII-Benchmark pii_benchmark_sample1000.json --repo-type dataset --revision 1d7fef6 --local-dir "$DATA/redact"
```

The loader reads `redact/pii_benchmark_sample1000.json` and warns if its sha256 differs from the file we used.

### Download Tonic PrivacyBench

No access request is needed. Download the 12 files under `human_annotations/` at the pinned revision into the `tonic-privacybench` folder:

```bash
huggingface-cli download TonicAI/Privacy-Bench --repo-type dataset --revision a79d9e80c5ee68f5dd79da8452e5eb1e1ba97a1e --include 'human_annotations/*' --local-dir "$DATA/tonic-privacybench"
```

The loader reads the 12 `tonic-privacybench/human_annotations/*.jsonl` files, one document per line, and warns if a file's sha256 differs from the one we used.

### Download PII-TRACE

No access request is needed. The set is 500 conversations in one parquet file, which the standard library cannot read, so one conversion step is needed (it needs `pyarrow` 14.0.1 or later). A document is one user message: the set scores exact spans per message, and its offsets are relative to that message. 500 conversations give 2,250 documents.

```bash
huggingface-cli download perplexity-ai/PII-TRACE data/train.parquet --repo-type dataset --revision 1c3eb67bbd43e8571b4433a9d3d76271f9970eb9 --local-dir "$DATA/pii-trace-download"
sha256sum "$DATA/pii-trace-download/data/train.parquet"   # 1f37039ca2a9c7a93d7b755e1603d5192424c61e61fcbf2ce9405f26705fd670
python -m opamibench.prepare_sets pii-trace "$DATA/pii-trace-download/data/train.parquet" "$DATA/pii-trace"
```

`prepare_sets` stops without reading the parquet when its sha256 differs from the pinned value. The loader reads `pii-trace/data/train.jsonl` and warns if its sha256 differs from the one we used.

### Download PIIBench

No access request is needed. Download the released test split, one file of 100,002 lines (139 MB), at the pinned revision into the `piibench` folder:

```bash
huggingface-cli download Pritesh-2711/pii-bench data/test.jsonl --repo-type dataset --revision 713f76a486e83c498ab173076abc9cca63918ae3 --local-dir "$DATA/piibench"
sha256sum "$DATA/piibench/data/test.jsonl"   # 5530244cd2322331dc968494094bf36c0785e75afa5c1ba59ec62a948bc9ed2c
```

PIIBench merges ten public datasets and marks each line with its source. The loader uses two of them, `nvidia_nemotron` (10,000 documents) and `gretel_finance` (3,874 documents), 13,874 documents with 107,490 gold spans. The other parts are never loaded, so no score, pooled figure or per-part row includes them. `ai4privacy_400k` (22,569 documents) and `ai4privacy_300k` (12,301 documents) are left out because Opami Protect (protect-v1) was trained on ai4privacy data and those documents overlap its training set. `isotonic_pii_200k` is left out because it is a probable mirror of ai4privacy `pii-masking-200k` and overlaps the training data. `conll2003`, `few_nerd`, `multinerd`, `wikiann` and `finer_139` are left out because they carry general NER labels and are not a PII test. The file has token labels, so the loader turns them into code-point offsets by finding each token in the text. The loader warns if the file's sha256 differs from the one we used.

### Generate SPY

SPY ships text with placeholders and fills them with fake names, emails and numbers when it loads. The result depends on the generator version, so the pinned settings are: revision `093be5a0235c9e15bc1c364f10ac48b9563de34c`, seed `42`, Faker `40.69.0`. You need Git with Git LFS and Python with `faker==40.69.0`, `pandas`, `tqdm` and `datasets`. `prepare_sets` runs SPY's own `SPY.py` functions unchanged; the only addition is that it also seeds Python's `random` module, which `SPY.py` uses to shuffle and never seeds.

```bash
GIT_LFS_SKIP_SMUDGE=1 git clone https://huggingface.co/datasets/mks-logic/SPY "$DATA/spy-code"
git -C "$DATA/spy-code" checkout 093be5a0235c9e15bc1c364f10ac48b9563de34c
git -C "$DATA/spy-code" lfs pull --include "data/*_placeholders.jsonl"
python -m opamibench.prepare_sets spy "$DATA/spy-code" 42 "$DATA/spy"
```

`prepare_sets` checks the sha256 of `SPY.py` and both placeholder files against the pinned commit and stops without running `SPY.py` when one is missing or different. This writes `spy/legal_questions.jsonl` (4,197 documents) and `spy/medical_consultations.jsonl` (4,491). The loader turns SPY's tokens into text and code-point offsets and warns if a file's sha256 differs from the one we used; the warning names the commit, seed and Faker version to check.

### Build the PII Arena files

PII Arena ships its build code, not its data. You get each source from its maker and run Arena's own builders at the pinned commit. You need Git and Python with `pyarrow`. The commands below were run end to end for all parts of both sets. The loader prints a warning if a built file differs from the one we used.

```bash
git clone https://github.com/Quakeer444/pii-arena "$DATA/arena-code"
git -C "$DATA/arena-code" checkout 1aa2c3f52d5bdf05f600a7843ffc230fd87badcb
mkdir -p "$DATA/pii-arena/BENCH/raw"
cp "$DATA/arena-code/datasets/samples.json" "$DATA/pii-arena/BENCH/samples.json"
```

Put the source files under `$DATA/pii-arena/BENCH/raw/` at these paths (Arena's `docs/sources.md` has the full map). Hugging Face files come from `huggingface-cli download <repo> --repo-type dataset --revision <revision> --local-dir <folder>`; the revision is the one in Arena's `datasets/catalog.json`.

| Raw path | Source |
|---|---|
| `nemotron-pii/data/test-00000-of-00001.parquet` | `nvidia/Nemotron-PII`, revision `b70ffaf5` |
| `it-support-tickets/train.parquet` (from `data/train.parquet`), `pii.json`, `retention.json` | `ameau01/synthetic-it-support-tickets` |
| `kiji/data/test-00000-of-00001.parquet` | `DataikuNLP/kiji-pii-training-data`, revision `0275550f` |
| `privy/privy-dataset.zip` | `beki/privy`, revision `dc137a6a` |
| `tonicai-privacy-bench/ground_truth/` and `tasks/` | `TonicAI/Privacy-Bench`, revision `5267775f` (Arena's pin, not the `tonic-privacybench` revision above) |
| `nym-pii-test.jsonl`, `nym-pii-validation.jsonl` (from `test.jsonl`, `validation.jsonl`) | `Wismut/nym-pii-multilingual-data` |
| `dialogpii/DialogPII.zip` | [Zenodo record 20863452](https://zenodo.org/records/20863452) |
| `redact/pii_benchmark_full.json`, for `pii-arena-multi` only | `guneeshv/REDACT-PII-Benchmark`, revision `1d7fef6`, after REDACT access is granted. This is the full file, not the 1,000-row sample |

Then build the parts:

```bash
cd "$DATA/arena-code/benchmark"
export BENCHMARK_DATA="$DATA/pii-arena"
python sets_en.py nemotron-pii ameau01 kiji-en tonicai dialogpii-en kiji-multi dialogpii-multi
python sets_code.py privy nym-en nym-multi
python sets_ru.py redact-multi           # pii-arena-multi only, needs the REDACT file
```

Each part ends up in `$DATA/pii-arena/BENCH/<part>/bench.csv`. For `pii-arena-en` you need `nemotron-pii`, `ameau01`, `kiji-en`, `privy`, `tonicai`, `nym-en` and `dialogpii-en`. For `pii-arena-multi` you need `kiji-multi`, `nym-multi`, `dialogpii-multi` and `redact-multi`.

### Rescore our raw outputs

No API key is needed. Run these from the root of this repository:

```bash
python -m opamibench score --public pii-arena-en --data "$DATA" predictions/public/pii-arena-en/*.jsonl
python -m opamibench score --public pii-arena-multi --data "$DATA" predictions/public/pii-arena-multi/*.jsonl
python -m opamibench score --public redact --data "$DATA" predictions/public/redact/*.jsonl
python -m opamibench score --public tonic-privacybench --data "$DATA" predictions/public/tonic-privacybench/*.jsonl
```

This gives the figures in [`results/public-sets.json`](results/public-sets.json). The Opami Protect figures there come from our own run, and no outside maintainer has published an entry on these sets yet. Every figure there for these sets has its raw output (no tool on the four sets is figures-only, so each can be rescored) in [`predictions/public/`](predictions/public/README.md).

Add `--by lang,type` (or either one) to `score --public` to get extra rows per language and per gold type: gold spans, fully hidden, missed (gold spans minus fully hidden), any overlap and the shares, with precision on language rows only. Type rows use the set's own labels (with `lang` when the set has several languages) and are left out, with one line on stderr, when a set's gold has no type; [`results/id-types.json`](results/id-types.json) maps the identifier labels of each set to shared ID-type names.

`python -m opamibench export-hf <dir>` writes the results as a figures-only Hugging Face dataset folder (four JSONL files and a card; no model, set text or predictions).

### Run a tool on a public set

```bash
mkdir -p runs
python -m opamibench run presidio --public pii-arena-en --data "$DATA" -o runs/presidio-pii-arena-en.jsonl
python -m opamibench score --public pii-arena-en --data "$DATA" runs/presidio-pii-arena-en.jsonl
```

The same works for the other sets, for example:

```bash
python -m opamibench run presidio --public redact --data "$DATA" -o runs/presidio-redact.jsonl
python -m opamibench score --public redact --data "$DATA" runs/presidio-redact.jsonl
python -m opamibench run presidio --public tonic-privacybench --data "$DATA" -o runs/presidio-tonic-privacybench.jsonl
python -m opamibench score --public tonic-privacybench --data "$DATA" runs/presidio-tonic-privacybench.jsonl
```

Install the tool as in [Run a tool again](#run-a-tool-again). `--limit 50` runs a quick test on the first 50 documents.

### How a set is counted

- **PII Arena** (`pii-arena-en`, `pii-arena-multi`): PII Arena's own span normalisation first, then every character of a labelled span must be masked. Precision counts characters. The score is also given per part.
- **REDACT** (`redact`): a labelled span is hidden when it lies inside one merged mask span. Precision counts mask spans, not characters.
- **PII-Trace, SPY and PIIBench** (`pii-trace`, `spy`, `piibench`): the REDACT rule. A labelled span is hidden when it lies inside one merged mask span. Precision counts mask spans, not characters. `piibench` uses only the `nvidia_nemotron` and `gretel_finance` parts.
- **Tonic PrivacyBench** (`tonic-privacybench`): a labelled span is hidden when every letter and digit inside it is masked; spaces and punctuation do not count. There is no precision.

Types do not count, and a skipped document is left out and counted, as for our own sets.

### What reproduces and what does not

- The `piix` and `bards_word` adapters (`piix-560m`, `piix-560m-r8`, `bardsai-v3`) were written again from the method of the shipped outputs, after those runs. Re-running both PIIX-560m settings gave exactly the shipped spans on the 1,310 documents outside the court sets. `bardsai-v3` does not reproduce exactly: the shipped run used an earlier version of our decoder, which joined neighbouring words a little more often. On the same 1,310 documents, 1,162 come out identical, fully hidden is 0.3 points lower (46.1% against 46.4%) and any overlap is the same. Their REDACT outputs were made with these adapters, so they reproduce with them.
- AWS Bedrock Guardrails and NVIDIA GLiNER-PII have no adapter. Where their outputs are shipped you can rescore them but not run them again.
- Opami Protect runs through the public API. Set `OPAMI_API_KEY` as described under "Run a tool again".
- The loader prints a warning when a file in your download differs from the one we used. The scores may then differ from ours.
- `OPAMIBENCH_PUBLIC_DATA=<folder> python -m unittest tests.test_public_reproduce` checks every shipped output against the figures in `results/public-sets.json`. A set is skipped when its folder or any file the loader needs is missing, so a partial Arena build (without the `redact-multi` part) checks `pii-arena-en` only.

## The data

Nine sets, described in [`data/README.md`](data/README.md):

| Set | Documents | Languages | Labelled details | What it is |
|---|---:|---:|---:|---|
| `gen_multi_a` | 240 | 10 | 6,696 | Emails and business texts we generated, in German, Hindi, Italian, Japanese, Korean, Dutch, Russian, Tagalog, Ukrainian and Chinese |
| `gen_multi_b` | 408 | 17 | 11,138 | The same kind of texts in 17 more languages |
| `gen_multi_c` | 192 | 8 | 4,881 | The same kind of texts in 8 languages with few public resources, such as Bambara, Khmer and Punjabi |
| `gen_en_es_fr_pt_230` | 230 | 4 | 2,190 | Emails and business texts we generated, in English, Spanish, French and Portuguese |
| `gen_en_es_fr_pt_96` | 96 | 4 | 2,244 | Emails and business texts we generated, in English, Spanish, French and Portuguese |
| `clean16` | 16 | 4 | 12 | Short texts, 7 of them with no private data at all |
| `ai4p128` | 128 | 4 | 1,632 | A sample of AI4Privacy's synthetic texts in English, Spanish, French and Portuguese, 32 each. Only some private details are labelled, so it counts for fully hidden and any overlap only |
| `legal128` | 128 | 1 | 1,944 | Passages from 128 European Court of Human Rights judgments of 2025, labelled by an AI model the way the Text Anonymization Benchmark labels them. No person has checked these labels |
| `echr_judgments_120` | 120 | 1 | 5,858 | European Court of Human Rights judgments from 2025 and 2026, labelled the way the Text Anonymization Benchmark labels them |

We generated the emails and business texts with AI models, following our annotation guideline, and marked each private detail as the text was written. The people, companies, numbers and addresses in them are invented. `ai4p128` comes from AI4Privacy's pii-masking-micro-100k (Ai Suisse SA, CC BY 4.0), also synthetic. The court judgments are public texts from HUDOC, the Court's database, and contain the names the Court published. They are not in this repository.

The European Court of Human Rights allows reproduction of its judgments only for certain uses, so the repository holds our labels and the HUDOC number of each passage for `legal128` and `echr_judgments_120`, not the text. `python -m opamibench fetch-court` downloads the texts from HUDOC (about 5 minutes) and checks each against our checksum, so the labels and every tool's outputs line up.

**Did Opami Protect see this data in training?** No. These sets were held out of every training run of Opami Protect, and we kept them on our own servers. We did use four of them to choose between versions and settings of Opami Protect before release, `gen_en_es_fr_pt_230`, `clean16`, `ai4p128` and `legal128`: a new version had to do at least as well on them as the one before. The four cloud services in the tables received the texts through their APIs in November 2026, so their makers may have seen them. Anyone may now train on this data, so a model released after November 2026 may score higher here for that reason.

## Licences

- Code: Apache-2.0 ([`LICENSE`](LICENSE)).
- Data we wrote and labelled, results and predictions: CC BY 4.0 ([`LICENSE-DATA`](LICENSE-DATA)). Credit "OpamiBench, Opami". Exception: `predictions/protegrity.jsonl` and `predictions/public/<set-id>/protegrity.jsonl` are outside this grant.
- Protegrity-PII outputs (`predictions/protegrity.jsonl`, `predictions/public/<set-id>/protegrity.jsonl`): not CC BY 4.0. They stay under Protegrity's own model licence, which allows non-commercial use including benchmarking. Credit "Protegrity-PII, (c) Protegrity".
- `ai4p128` texts and labels: Ai Suisse SA, from AI4Privacy pii-masking-micro-100k, CC BY 4.0.
- Court judgment texts: (c) ECHR-CEDH, from HUDOC (https://hudoc.echr.coe.int). Not in this repository; `fetch-court` downloads them. The link to each judgment is the `hudoc.url` field of each row in `data/legal128.jsonl` and `data/echr_judgments_120.jsonl`.
- Third-party code and models: see [`NOTICE`](NOTICE).

## Tell us

If your numbers differ from ours, publish them, and open an issue so we can look. To submit a tool's outputs or a correction, see [`CONTRIBUTING.md`](CONTRIBUTING.md); to report a security, licence or data problem privately, see [`SECURITY.md`](SECURITY.md). Anyone may test Opami Protect and publish the result, with no review by us. For a key to the Opami Protect API, register at [console.opami.ai](https://console.opami.ai).
