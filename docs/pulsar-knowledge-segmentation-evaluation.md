# Pulsar knowledge segmentation evaluation

Keep fixed, overlapping chunks in the staging release. The sentence and paragraph variant did not improve exact-source retrieval or establish a reproducible answer-quality or citation gain.

| Published staging snapshot, 188 ranked cases | Fixed | Sentence and paragraph |
| --- | ---: | ---: |
| Heuristic hits | 143 | 142 |
| First-position heuristic hits | 123 | 123 |
| Exact source within top five | 11 of 16 | 11 of 16 |
| Evidence concept coverage | 67.27% | 67.63% |
| Retrieval P95 | 3.171 ms | 2.563 ms |
| Estimated evidence input P95 | 1,420 tokens | 1,374 tokens |

The exact-source metric grades retrieval. The live English answer pair explained that a genuine citation can fail to support a claim and suggested checking the primary source and the inference. Neither response supplied a clickable citation. The fixed version used 2,376 input and 405 output tokens. The candidate used 2,365 input and 357 output tokens. This pair does not establish a general cost saving. Provider billing was not verified.

A Persian response was truncated in the first run. A second run timed out at the provider before a multilingual comparison was completed. These failures limit the generated-answer sample. The separate offline comparison used a broader local corpus and likewise tied on exact-source retrieval, with 14 of 16 matches in the top five for both variants.

- [Published staging benchmark and first generation attempt](https://github.com/hsdarestani/gravitas/actions/runs/48316231882)
- [Staging benchmark repeat and provider timeout](https://github.com/hsdarestani/gravitas/actions/runs/48316496488)
