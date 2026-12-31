# References and what each one changed

Consulted on 30 December 2026. For the papers, the arXiv record and abstract were read, not every full text.

| Source | What it says | What Quorum does with it |
|---|---|---|
| Council Directive 93/13/EEC, Annex, points 1(a) to 1(q) ([text](https://www.legislation.gov.uk/eudr/1993/13/annexes)) | Indicative list of terms that may be unfair to consumers | The three reviewers' checklists follow it; the letters are in `orchestrator.py` |
| Spanish Royal Legislative Decree 1/2007, art. 85 ([BOE](https://www.boe.es/buscar/act.php?id=BOE-A-2007-20555)) | Unfair terms that leave the contract to the trader's will | Cross-check of the same checklist against Spanish law |
| Lippi et al., CLAUDETTE ([1805.01217](https://arxiv.org/abs/1805.01217)); Chalkidis et al., LexGLUE ([2110.00976](https://arxiv.org/abs/2110.00976)); [dataset, CC BY 4.0](https://huggingface.co/datasets/coastalcph/lex_glue) | Terms of service with potentially unfair sentences labelled in eight categories | Benchmark data, and the content removal and "contract by using" items |
| Zhang et al., *Stop Overvaluing Multi-Agent Debate* ([2502.08788](https://arxiv.org/abs/2502.08788)) | Debate often fails to beat simple single-agent baselines; mixing different models helps | Agents run on different models, and the benchmark includes a single-model baseline |
| Huang et al., *LLMs Cannot Self-Correct Reasoning Yet* ([2310.01798](https://arxiv.org/abs/2310.01798)) | Models struggle to correct themselves without external feedback | A finding is repaired only with the error reported by the checker |
| Gou et al., CRITIC ([2305.11738](https://arxiv.org/abs/2305.11738)) | Correcting with feedback from external tools | Same: quote search and arithmetic are code, not opinions |
| Liu et al., *Who Checks the Citations?* ([2606.21155](https://arxiv.org/abs/2606.21155)) | All tested models struggle with subtle citation errors | Quotes are checked by literal search, never by a model |
| Sójka et al., *Accurate Legal Reasoning at Scale* ([2605.02472](https://arxiv.org/abs/2605.02472)) | A model translates the legal text once into a typed graph, and code executes it | Same split in the cost simulator: the model reads, code calculates |
| Wang et al., *Know Your Limits* ([2606.16118](https://arxiv.org/abs/2606.16118)) | Models can claim formal reasoning that they did not carry out | Comparisons with legal limits run in code, whatever the model says |
| Yadav et al., *LegalHalluLens* ([2606.18021](https://arxiv.org/abs/2606.18021)) | A debate with a sceptic reduces made-up detections by 45% | Supports the challenger; their figure is not ours |
| Watson et al., *LAW* ([2412.11063](https://arxiv.org/abs/2412.11063)) | Agents with specific tools do better at tasks such as termination dates | Supports small tools for dates and sums |
| Spanish laws in `quorum/catalogue/spain.json`, consolidated texts from the [BOE](https://www.boe.es/datosabiertos/) | Accessibility, equality, public contracts, RITE, consumers, late payment | The closed catalogue of the legal checks |

In a short search of contract review tools and papers on 30 December 2026 we did not find one that lets the person
signing simulate the cost and negotiate terms from verified quotes. That is not proof that none exists.

Related work considered but not used: CUAD ([2103.06268](https://arxiv.org/abs/2103.06268)), ContractEval
([2508.03080](https://arxiv.org/abs/2508.03080)), CLAUSE ([2511.00340](https://arxiv.org/abs/2511.00340)), 3CEL in Spanish
([2501.15990](https://arxiv.org/abs/2501.15990)), Chilean terms of service
([2502.00865](https://arxiv.org/abs/2502.00865)) and PAKTON, a multi-agent system for questions about contracts
([2506.00608](https://arxiv.org/abs/2506.00608)).

The checklist helps to find terms worth reading. It does not decide whether a term is unlawful, and the Directive
covers consumer contracts, not contracts between companies.
