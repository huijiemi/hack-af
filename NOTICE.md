# License scope and third-party notices

## Original code and contributions

The [MIT License](LICENSE.md) covers original hack-af code and documentation
that the project and its contributors have the right to license. This includes
the project's own predictor code, tooling, tests and workflows. See the
[contribution guide](CONTRIBUTING.md) for the terms for new contributions.

The MIT grant excludes the frozen `benchmark/` kit, the data and derived
table described below, and third-party materials. Keep their respective
licenses, notices and source credits with any authorized copies.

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
  The [V0 table](submission/counts.json) aggregates 420 selected examples.
  See [how it was derived](rules/provenance.md).
  Carry these credits, source and license links, and the description of
  changes with any separate authorized distribution of the data or table.

## Evaluation software

- [TM-align](benchmark/TMalign.cpp) by Y. Zhang and J. Skolnick is included
  with the original notice and references in its header. Keep them with copies.
- The public evaluation files come from the AF-Contest 1.0.0-rc.1 practice kit.
  [File digests](benchmark.sha256) identify the snapshot. Redistribution
  terms for the kit's evaluator, runner, packaging tools and build scripts
  remain to be confirmed with the rights holders.
