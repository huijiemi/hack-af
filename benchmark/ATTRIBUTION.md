# AFDB v6 development subset

Source: [AlphaFold Protein Structure Database](https://alphafold.ebi.ac.uk/download),
EMBL-EBI and Google DeepMind, UniProt reference proteomes.
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/).
See manifest.csv for original entry links and metadata.json for archive URLs and hashes.

This independently assembled subset contains predicted structures. The organizer
filtered and sampled records, extracted N, CA, C, O, renumbered chain A from 1
and wrote PDB coordinates to 0.001 Å. B factors were reset to zero.
Mean CA pLDDT comes from the original mmCIF. pTM is unavailable.
The subset covers three proteomes and cannot establish absence from the whole database.

- [Fleming et al., Journal of Molecular Biology (2025)](https://doi.org/10.1016/j.jmb.2025.168967)
- [Jumper et al., Nature (2021)](https://doi.org/10.1038/s41586-021-03819-2)
