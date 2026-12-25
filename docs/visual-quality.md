# LocalViz v2 audit and next experiments

[Use LocalViz](localviz.md) · [Machine-readable results and hashes](localviz-audit.json)

## What passed

The checked archive contains 7,504 source records. All 7,482 retained rows match the six Colab chat and metadata files byte for byte. All 7,848 selected panels recompile to the archived gallery outputs. The 22 quarantine IDs are separate. No duplicate retained ID, exact nonempty compiled panel set across splits, normalized request across splits, family leakage or split-group leakage was detected. These checks do not exclude near-duplicates or conceptual overlap.

| Split | Records |
| --- | ---: |
| Training | 5,967 |
| Validation | 771 |
| Test | 744 |

The port of the historical numerical checks recomputed 10,544 counted units across 1,726 examples in 18 families. This includes derivatives, RC curves, projectile paths, search, sorting and knapsack. The old audit reads a total from the summary. Two older invariant checks expect obsolete view IDs for voltage dividers and bandwidth-delay products. The new checks read the actual v2 drawing labels. The other 5,756 retained records have no family-specific numerical check here.

The instrumented JavaScript replay drew 7,848 archived panels plus a new map and invoked 34,058 range endpoints without a runtime failure. The harness uses simulated elements and canvas methods. This cannot measure browser layout, pixel correctness, physical accuracy or touch performance.

## Problems worth fixing

| Finding | Impact and action |
| --- | --- |
| Three overlapping label pairs in training row 5690, ID `eb6e58a37d02ef26` | At the DNA strand crossings, two labels occupy the same position. Move labels off the crossings with leader lines in the next dataset. The audit reports direct text anchors rounded to 0.01 units. It misses transformed groups, text widths and other near-overlaps. |
| 806 selected plot or scatter panels requested focus | Archive drawing logic ignored the selection. The new renderer emphasizes the chosen series. The scatter adapter restores focus from the validated design after compilation. |
| 6,683 prompts give one candidate and always pick it | Only 780 give two options. 395 select one and 385 select both. The 19 empty results all have no candidates. Add plausible distractors and requests where displaying any of the available views is misleading. |
| Only 265 distinct serialized design targets, one repeated 1,368 times | A small loss may reflect repeated output patterns. Compare against a deterministic baseline by family, view choice, layout and focus. |
| A constant empty design compiles on 7,482 of 7,482 rows | Compiler validity is a format check. Report nonempty coverage on positive cases, false visuals on negative cases, selected-view precision and recall, and separate fallback counts. Never count a fallback as model success. |
| Candidate geometry and values are supplied in advance | The trained designer cannot author a novel interactive simulation by itself. Evaluate natural-language brief generation separately from the design model. |

## Better explanations to build next

| Ask | Current behavior | Experiment and acceptance test |
| --- | --- | --- |
| “Why does a larger resistor slow charging?” | Pin the time axis and adjust R. Charge, current and voltage respond together. | Add a second reference curve with the old R. Compare at the same time and verify the analytical value at one time constant. |
| “Why did this binary search discard the left half?” | The trace shows steps and an active cell. Authored search briefs can also show intervals. | Generate the trace from a real search algorithm and expose target selection. Test missing values, duplicates and the interval invariant at every step. |
| “Where could a satellite be seen from Delft?” | The map shows supplied positions. A separate motion panel illustrates a circular orbit. | A deterministic ephemeris processor should feed a ground track, elevation chart and one shared time slider. Validate units, epoch, date-line handling and horizon crossings before claiming visibility. |
| “What changes when the ADC sample rate drops?” | Archived sample points and their continuous reference can be inspected. | Introduce typed frequency and sample-rate controls. Recompute samples and spectrum together with an explicit Nyquist ambiguity warning. |

Keep v2 immutable for continuation. Build a separate version for richer controls, typed units, parameter ranges, linked state, alternative valid layouts, and renderer feedback. Split by concept and generator lineage before creating variations. Use validation for decisions. Freeze the candidate before independent final evaluation. This integrity replay did not score a trained model.

## Reproduce

From the checkout, point the paths at extracted archives. Omit the optional second argument pair when the Colab copy is unavailable. The tools read data only. Node is a development dependency for the drawing replay.

```bash
PYTHONPATH=src .venv/bin/python tools/audit_v2.py "$HOME/ai/localviz_v2" \
  --training-data "$HOME/Downloads/LocalViz_Colab_Data/localviz_v2/data"
node tools/render_v2.cjs "$HOME/ai/localviz_v2"
```

The Python command exits nonzero on integrity errors. Inspect the separate review list even when the command succeeds. Run the [browser check](webui.md) and inspect real b13700 chat history, streaming, frames, switching and HTP logs on the phone.
