# Raw outputs on the public test sets

Each file `<set-id>/<system>.jsonl` holds one tool's output on one public test set: document ids and character offsets (code points), one document per line, in the format `python -m opamibench run` writes. A document the tool refused carries `skipped` instead of `spans`. `results/public-sets.json` names the file behind each figure.

No text, labels or gold annotations from the sets are in these files, and the sets themselves are not in this repository. Each set keeps its maker's terms:

- **PII Arena** (github.com/Quakeer444/pii-arena, code under the MIT License). Its parts keep their upstream licences, as recorded in Arena's `LICENSES/README.md`: nemotron-pii (NVIDIA, CC BY 4.0), ameau01 (MIT), kiji-en and kiji-multi (Dataiku, Apache-2.0), privy (MIT), tonicai (Tonic AI, CC BY 4.0), nym-en and nym-multi (MIT), dialogpii-en and dialogpii-multi (Roller et al., CC BY 4.0), redact-multi (REDACT Dataset Terms, see below).
- **REDACT** (huggingface.co/datasets/guneeshv/REDACT-PII-Benchmark). The files under `redact/` and the `redact-multi:` lines under `pii-arena-multi/` are derived from REDACT and are shared under the REDACT Dataset Terms v1.0: https://github.com/guneeshvats/REDACT-PII-Benchmark/blob/main/DATASET_TERMS.md. REDACT is synthetic benchmark data. Its identifiers do not belong to real people. Citation: Guneesh Vats, Anubha Agrawal, Shikha Singhal, Ajita Dash, Praison Selvaraj, Vidhan Jhawar, Ranga Prasad Chenna, and Bharadwaj Y M G. "REDACT: A Systematically Controlled Multilingual Benchmark for Personal Information Detection." EMNLP 2026 Industry Track.
- **Tonic PrivacyBench** (huggingface.co/datasets/TonicAI/Privacy-Bench, Tonic AI, CC BY 4.0). Its data is fully synthetic.
- **PII-TRACE** (huggingface.co/datasets/perplexity-ai/PII-TRACE, Perplexity AI). The dataset's own LICENSE file and card say MIT; the arXiv paper's header says CC BY-NC-ND 4.0. No outputs on this set are published yet.
- **SPY** (huggingface.co/datasets/mks-logic/SPY, Savkin, Ionov and Konovalov, CC BY 4.0). The text is generated locally with Faker; no outputs on this set are published yet.
