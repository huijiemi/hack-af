# Distribution and attribution

## Original code and contributions

This repository is under private review. The owner has not yet selected a
license for the original code or terms for incoming contributions. Access
alone does not grant a project-wide redistribution license. Before a public
release, confirm the rights to distribute the predictor, the evaluation kit
and contributed material, and record the license and contribution terms here.
See the [contribution guide](CONTRIBUTING.md) for how to document provenance.

## Data and derived statistics

AlphaFold Data Copyright (2022) DeepMind Technologies Limited.

- The [AlphaFold Protein Structure Database](https://alphafold.ebi.ac.uk/download)
  reference proteomes are from EMBL-EBI and Google DeepMind. The sequences
  and accessions are from the [UniProt Consortium](https://rest.uniprot.org/help/license).
  See the [CC BY 4.0 terms and disclaimer](https://creativecommons.org/licenses/by/4.0/legalcode.en).
- The development archive includes an index of 12,901 sequences and their
  selection status. The 1,000 scored examples are a subset. Their backbones
  were filtered, extracted, renumbered and reformatted. See the [changes
  and citations](benchmark/ATTRIBUTION.md) and the archive's manifest.
  The [V0 table](rules/provenance.md) aggregates 420 selected examples.
  Carry these credits, source and license links, and the description of
  changes with any separate authorized distribution of the data or table.

## Evaluation software

- [TM-align](benchmark/TMalign.cpp) by Y. Zhang and J. Skolnick is included
  with the original notice and references in its header. Keep them with copies.
- The public evaluation files come from the AF-Contest 1.0.0-rc.1 practice kit.
  [File digests](benchmark.sha256) identify the snapshot.
