# OpamiBench data

Nine JSONL files, one document per line:

```json
{"id": "de:gen-multi-a-de-001", "set": "gen_multi_a", "lang": "de", "text": "...",
 "gold": [{"start": 5, "end": 20, "type": "person.name.full"}], "complete_labels": true, "clean_control": false}
```

- `start` and `end` are Python string indexes: Unicode code points, end excluded. `text[start:end]` is the labelled detail.
- `gold` holds every detail the scorer counts. The scorer ignores `type`. We keep it so you can see what each detail is.
- `complete_labels` is false only in `ai4p128`, where some private details are not labelled. The scorer counts those documents for fully hidden and any overlap, and leaves them out of precision and false positives.
- `clean_control` is true for the 7 documents in `clean16` that contain no private data. They measure how often a tool masks something in a clean text.
- `lang` is an ISO 639-1 code.
- In `legal128.jsonl` and `echr_judgments_120.jsonl` the row has no `text`. It has `text_length` (characters of the text), `text_sha256` (SHA-256 of the UTF-8 text), and `hudoc`: `url` (the judgment on HUDOC), `paragraphs` (first and last paragraph of the passage) and `edits` (changes to apply to the extracted text, empty for almost every row). `python -m opamibench fetch-court` writes the full rows, with `text`, to `data/hudoc/<set>.jsonl`.

## The sets

| File | Documents | Characters | Labelled details | Source |
|---|---:|---:|---:|---|
| `gen_multi_a.jsonl` | 240 | 215,083 | 6,696 | Generated, 10 languages, 24 documents each |
| `gen_multi_b.jsonl` | 408 | 371,614 | 11,138 | Generated, 17 languages, 24 documents each |
| `gen_multi_c.jsonl` | 192 | 165,206 | 4,881 | Generated, 8 languages, 24 documents each |
| `gen_en_es_fr_pt_230.jsonl` | 230 | 77,094 | 2,190 | Generated, en 60, es 57, fr 56, pt 57 |
| `gen_en_es_fr_pt_96.jsonl` | 96 | 82,887 | 2,244 | Generated, en, es, fr, pt, 24 each |
| `clean16.jsonl` | 16 | 4,188 | 12 | Generated, en 3, es 6, fr 4, pt 3 |
| `ai4p128.jsonl` | 128 | 93,148 | 1,632 | AI4Privacy sample, en, es, fr, pt, 32 each |
| `legal128.jsonl` | 128 | 188,612 | 1,944 | Passages from European Court of Human Rights judgments, text fetched with `fetch-court` |
| `echr_judgments_120.jsonl` | 120 | 1,078,616 | 5,858 | European Court of Human Rights judgments, text fetched with `fetch-court` |

Languages: gen_multi_a de, hi, it, ja, ko, nl, ru, tl, uk, zh. gen_multi_b ar, bg, bn, ca, cs, da, fa, he, id, ms, nb, pl, ro, sl, sv, th, vi. gen_multi_c af, bm, km, lb, lv, my, pa, sw.

**Generated sets.** AI models wrote the emails, messages and business documents, following our annotation guideline (159 types of private and sensitive data). Each private detail was marked in the text as it was written, and the labels come from that markup. The people, companies, numbers and addresses are invented. Every generated document is labelled in full: a detail that is in the text and not in `gold` counts against a tool as a false positive.

**AI4Privacy sample (`ai4p128`).** 128 synthetic texts from AI4Privacy pii-masking-micro-100k (revision `3cd59c65631280839f830d3ba96dcdfe1785cab1`, validation split), by Ai Suisse SA under CC BY 4.0. We took the first 32 texts per language in English, Spanish, French and Portuguese after sorting by the SHA-256 of the text, kept texts of 500 to 1,200 characters, and dropped exact repeats and texts that matched our training or development data. The labels are AI4Privacy's own (19 types such as names, dates, emails, phone and ID numbers). They do not cover every private detail in the text, so `complete_labels` is false.

**Court passages (`legal128`).** One passage of 500 to 2,500 characters from THE FACTS of each of 128 European Court of Human Rights judgments delivered in 2025, from HUDOC. The text is not in this repository: `fetch-court` downloads it. We ordered the 2025 English judgments by a fixed hash of their HUDOC id, took one judgment per group of related applications, skipped cases without a usable facts passage, and left out every case and application in the Text Anonymization Benchmark. An AI model labelled each passage with the TAB scheme: `gold` holds the 1,944 DIRECT and QUASI identifiers and leaves out the 647 mentions marked as not needing masking. No person has checked these labels.

**Court judgments (`echr_judgments_120`).** 120 judgments of the European Court of Human Rights delivered in 2025 and 2026, from HUDOC. The text is not in this repository: `fetch-court` downloads it. We kept the PROCEDURE and THE FACTS sections. We labelled them with the scheme of the Text Anonymization Benchmark (Pilán et al., 2022): `gold` holds the DIRECT and QUASI identifiers, and leaves out the mentions TAB marks as not needing masking. A second annotator labelled 30 of the documents again. The mean span F1 between the two passes was 0.93. None of these judgments is in TAB itself.

**Fetching the court texts.** The European Court of Human Rights allows reproduction of its judgments only for certain uses, so we ship labels and locators, not text. `fetch-court` downloads each judgment, cuts out the passage, and checks its length and SHA-256 against the row. HUDOC changed one judgment (`001-252381`) after we took our copy, and its row carries a one-character edit back to the text we labelled. If HUDOC changes another judgment, `fetch-court` reports its id and writes no file for that set, so running a tool again on that set waits for an update to this repository that adds an edit. Scoring is not affected, because it uses only offsets.

**Change back.** When the Court permits reuse, the lines to change back are listed in the docstring of [`../opamibench/hudoc.py`](../opamibench/hudoc.py).

**Overlap.** The 16 texts of `clean16` also appear in `gen_en_es_fr_pt_230`. No other text appears in two sets. Pooled scores count them twice, as the published run did.

**Not in training.** These sets were held out of every training run of Opami Protect. Four of them, `gen_en_es_fr_pt_230`, `clean16`, `ai4p128` and `legal128`, were used to choose between versions and settings of Opami Protect before release.

**Checksums.** We built these files from our frozen copies after checking each copy's SHA-256. For the two court files, `text_sha256` and `text_length` in each row do the same for the fetched text. Their document, character and label counts match our own audit of the sources. `SHA256SUMS` lists the hashes of the files here. `python -m unittest discover tests` checks every file against it.

Licence: CC BY 4.0, see `../LICENSE-DATA`. `ai4p128` is Ai Suisse SA's data under CC BY 4.0. The judgment texts are not in this repository. They are (c) ECHR-CEDH, from HUDOC, and reuse follows the Court's terms. Our labels, text lengths, checksums and locators are CC BY 4.0.
