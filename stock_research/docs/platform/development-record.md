# Development record and AI attribution

| Version and date | Recorded work | Evidence |
| --- | --- | --- |
| Legacy v1, November 2026 | Local dashboard, synthetic paper ledger, and historical single-split discount-entry experiment. | [Existing project README](../../README.md) |
| Research v2, November 2026 | Chronological 14-quarter historical comparison with a deliberately preserved negative result, conservative OHLC timing assumptions, and independent ledger reconciliation. | [Research methods](../../research_v2/README.md) |
| Platform 0.1.0, 2026-11-25 | Source-backed candidate catalog, product requirements, implementation plan, prospective protocol draft, and synthetic baseline comparison. | [Platform README](README.md) · [Strategy catalog](../../platform/strategies.json) |
| Plan-screen increment, catalog 0.2.0 | Added an offline, versioned plan input and explicit candidate and exclusion reports. The examples cover a structural match and an empty shortlist. | [Reuse instructions](README.md#reuse-with-a-different-plan) · [Example plan](examples/quarterly-balanced.json) |
| Plan comparison preview | Added a continuous, cash-flow-aware synthetic GBP ledger for 60/40 and three matched controls. Users can change horizon, funding and cost assumptions in a reproducible comparison. Added a local GitHub archive builder with a source allowlist. | [Comparison instructions](README.md#compare-a-plan-with-three-controls) · [Second example](examples/quarterly-short.json) |
| Bilingual research preview | The owner approved a public MIT release with English and Simplified Chinese entry points. The release inventory limits the archive to source, documentation, tests and shareable examples. | [Release builder](../../platform/release_preview.py) · [Package verification](../../tests/test_platform_release_preview.py) |
| Public presentation, December 2026 | Reframed the bilingual landing pages around the owner’s first investing question, the negative historical result, and a reproducible change to the example plan. Added the attributed original research chart. | [English entry](../../../README.md) · [简体中文入口](../../../README.zh-CN.md) · [Chart provenance](../../research_v2/README.md#historical-chart-provenance) |

The pre-public records summarize inspectable files and study outputs. Git history begins with the public research preview.

| Area | Human contribution | ChatGPT/Codex contribution |
| --- | --- | --- |
| Product scope | Defined the personal and portfolio goals, the low-maintenance and low-cost preference, the research deliverables, and the paper-only boundary. | Structured requirements, acceptance checks and milestones, then implemented the first increment within that scope. |
| Research and decisions | Requested credible evidence, common baselines, and preservation of prior failure. Exact product and risk limits still require owner decisions before a prospective protocol can be frozen. | Located and cross-checked sources, distinguished literature and local evidence, proposed experiment rules, and recorded unresolved questions. |
| Software verification | User review and account-specific eligibility are separate from this development record. | Added and ran deterministic tests, checked current local behavior, and reported scope and unresolved validation. |

Future releases should record the rule version, repository revision, data manifest digest, test results, manual acceptance, negative findings, and changes to the prospective schedule. Chronological research results and software demonstrations carry separate provenance.

## Platform 0.1.0 verification

- Catalog validation loaded 7 strategy records and 20 source records, including four draft candidates. Edge cases rejected duplicate entries, invalid approval states, invalid evidence grades, and credential-bearing URL forms.
- The fictitious fixture used a £300 opening balance and a common £60 contribution. The final illustrative equity price was £8 with a 1% estimated cost to sell. Cash reconciled to £360. Independent unit arithmetic gives 36 and 38.5 units for the two risky accounts, corresponding to £285.12 and £304.92 net. This is a hand-checkable loss scenario.
- The platform adds 11 automated tests. The complete regression rerun passed all 42 tests. The first sweep saw one Windows file-replacement error in the legacy paper ledger and the rerun passed. This observation remains an operations risk for a future background demonstration.
- The existing research export separately reconciled 56 evaluable portfolio rows, 8,670 diagnostic rows, 11 manifest tables and 15 fold rows. This is a check on preserved evidence.

## Plan-screen verification scope

The user identified reuse by other readers as a publication goal. Codex implemented the plan input, structural screening and portable documentation. The test fixtures exercise reusable account constraints and the boundary between screening and validation. Historical portfolio results and later evidence against a reader's plan require separate evaluation.

The user authorized the minimum end-to-end comparison. Codex implemented the shared synthetic market path, 60/40 rules, controls, return accounting and archive builder. Independent verification re-derived cash, shares, terminal value, time-weighted return and drawdown from the ledgers. Real input approval and source licensing remain separate milestones.

## Public presentation review

The previous landing page opened with a screenshot, a video file link and a CLI feature description. The revised English and Chinese entry pages lead with the research question and the result that changed the project. Readers can download the demo, open the historical evidence, or run the example. The text walkthrough records the same change shown in the video, from 60 to 24 months with the monthly deposit fixed. The study links lead to the method, the original aggregate figure and its data source. Both entry pages expose the same actions in their own language.

Career Intelligence Lab and Palette Lab use their public sites to offer examples that visitors can act on in a browser. Here the public repository is the landing page and the reproducible comparison runs locally. A separate static page would mostly duplicate the same story and media. The bilingual README can be revised as one release with the example and evidence. First-visit comprehension still needs direct observation with readers. [Public project presentation guide](https://github.com/GuanyuZooou/career-intelligence-lab/blob/75d39b812609e8f065d05454c82037de0194e423/docs/public-project-presentation.md)
