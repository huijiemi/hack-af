# Backbone prediction by local statistics and discrete peptide growth

The only code is predict.py. It needs NumPy, the standard library and one table
of aggregate counts, counts.json. Prediction uses no reference files.

## Development statistics

The development metadata identifies AF2 as the model family. I inspected example
sequences, coordinate records and rough class frequencies. To obtain the table
I read the 420 rows returned in the supplied database by
`SELECT sequence,reference,fold_class FROM cases LIMIT 420`. The class column
was used only to summarize the prevalence of local shapes. No reference
sequences, identifiers, fragments or coordinate examples are stored here.

For every center i with two residues available on either side, define d(k,j)
as the Euclidean distance in angstroms from CA at j to CA at j+k.
Apply the following in order, with strict inequalities.

* H if both d(3,i-2) and d(3,i-1) are between 4.5 and 5.83, and
  5.2 < d(4,i-2) < 7.4.
* E if d(2,i-1) > 6.35 and both three-step distances exceed 8.3.
* C otherwise.

These are hand-chosen ranges around the distances expected in an ideal
alpha helix or an extended peptide. They are coarse shape labels.
For each center increment counts[label][6+j][amino acid at i+j] once for
each j from -6 through 6 for which i+j exists. Counts pool all structures.
Neither the development scores nor an optimizer set any parameters.

## Secondary structure

In secondary(), add eight pseudocounts per amino acid for stability and normalize
each row to a distribution. For H and E sum the natural log ratios against C
over available offsets, with a linear taper 1 - 0.065 |j| to reduce the influence
of the noisy outer positions. Smooth by symmetric five-site (H) and three-site
(E) averages whose coefficients are given in the two convolve calls.

Choose the maximum total score by prefix dynamic programming over disjoint
segments with at least two intervening coil positions. Coil scores zero.
A helix scores h - 0.02 - 0.25 max(e,0) per position, and a strand scores
e - 0.15 - 0.32 max(h,0). Each pays 1.8 plus 0.07 times squared excess length
above 15 for H or 5 for E. Allowed lengths are 6 to 25 and 3 to 8 respectively.
These are my heuristics to suppress isolated calls and prefer continuous helices
and shorter strands when there is weak or overlapping evidence.

## Geometry and search

rotation(), residue() and extend() advance the N-CA bond frame by ordinary
internal-coordinate rotations. Distances N-CA, CA-C, C-N and C-O are conventional
idealized peptide values 1.458, 1.525, 1.329 and 1.231 angstroms. Angles N-CA-C,
CA-C-N, C-N-CA and CA-C-O are 111.2, 116.2, 121.7 and 120.8 degrees.
Peptide bonds are trans. Oxygen is placed opposite the following N in the
peptide plane. STATES contains my discrete phi/psi examples near the helical,
extended, polyproline-like and turn regions of the Ramachandran map.

blocks() groups a run with its preceding turn and splits off seven-residue
chunks of long coils. candidates() samples 48 alternatives per block from
the explicit lists of state indices, with repetitions specifying relative
frequencies. Helices have small torsion variation, strands somewhat more,
and coils have a wider choice with positive phi favored for Gly and restricted
phi for Pro. predict() seeds NumPy with the supplied integer modulo 2^32.

On the first attempt, if an ordinary predicted coil site (neither Gly
nor Pro) immediately precedes Pro, change its sampling list even across
a block boundary. Move two duplicate state 0 slots to states 4
and 6, and one duplicate state 7 slot to state 6. This gives states
3, 4 and 6 together 7 of 11 slots instead of 4. This is the most mass
these three can have while keeping all seven original states represented
in eleven slots. The extra slots favor 6 and 4, the two most frequent
nearest states at these sites in the pilot (minimum sum of squared
wraparound phi and psi differences among the seven choices).
The generator calls for a given block and attempt stay the same. A different
accepted fragment can still change later backtracking. Retries use the
original lists.

The rationale comes from the 420 public AFDB v6 chains behind counts.json
(see [selection](../rules/provenance.md) and [data credit](../benchmark/ATTRIBUTION.md)).
At ordinary reference C centers, psi modulo 360 lay in [90, 210) degrees
for 1,135 of 1,579 sites followed by Pro and 8,598 of 22,581 other sites.
Here psi is the N-CA-C-N(next) dihedral. This band includes states 3, 4
and 6 among the seven choices. The counts motivated a hand-set proposal,
with no new table or score fitting. Reference labels can differ from
predicted labels, and fewer compact draws can hurt tight turns. To isolate
the change, remove just the pre-Pro branch and compare paired predictions
with the same seed. OpenAI Codex (GPT-6) chose the rule, examined aggregate
geometry and wrote the change and tests for a user-requested experiment.

On the first attempt, also include short helical turns in predicted coil. The
minimum H segment length is six. A shorter helical stretch could be missed,
and independent draws give state 0 at four consecutive ordinary coil sites
with probability (3/11)^4 per candidate, or (3/11)^3 times 1/11 when the
window ends immediately before Pro. For each four-site C window without
Gly or Pro, in order, set those four positions to state 0 in six separate
rows, overriding even a pre-Pro draw there and retaining the other sampled
positions. A block of exactly four residues needs only one such row because
there is no surrounding context to vary.
The seven-site coil limit gives at most four windows, so at least 24 of 48
rows remain independent draws. Retries keep the original sampler. This
hand-set allocation consumes no extra random numbers or search slots.

An actual loop may need to reverse direction, and compactness may favor
too many short helices. Compare against independent sampling with the same
seed to test whether including these turns helps. The four-site proposal
from PR #35 used no new data or fitting. OpenAI Codex (GPT-6) proposed
that sampling change, wrote the implementation and designed the regression
checks for a user-requested independent experiment.

rank() minimizes a weighted sum of squared CA distances. For the first
block, each candidate uses its own unweighted CA centroid for compactness.
Later blocks use the previous CA centroid. The scale is 0.012 and the weights
are 1.45 for AILMFVWYC and 0.75 otherwise to favor nonpolar burial.
The tip independently uses the origin for the first block and the previous
CA centroid thereafter. It pays 0.1 times squared shortfall below radius
1.7 times the cube root of the current chain length to leave room to continue
growing.

This first-block heuristic adapts the centroid idea from hack-af PR #8.
It removes the preference for compactness around the first CA while retaining
the pilot's endpoint penalty. PR #8 used the candidate centroid for both
terms. The distinction can be tested by restoring origin-based compactness
alone. A compact first block may be inappropriate for extended segments,
and the retained endpoint preference may still bias growth. No new data
or fitted parameters are used. OpenAI Codex (GPT-6.3 Astra) proposed this
variant, wrote the implementation and designed its regression checks. Each new nonadjacent CA pair pays 0.45 times
the positive part of 23 minus its squared distance to discourage close packing
below about 4.8 angstroms. clear() checks all new nonadjacent backbone atom
pairs at a stricter-than-required 2.05 angstrom minimum. Take the first clear
candidate among the best 12. On failure retry with all torsion states available
at the first three positions. If still trapped, back up two blocks and resample.
After nine failures use a single ideal helix to ensure a continuous chain.
The search sizes are hand-set runtime limits. Energy scales and torsion mixtures
are hand-chosen qualitative preferences, with no fitted weights.

## Limitations

Local composition and ideal geometry cannot recover unique long-range contacts.
The search is greedy, with no explicit sheet pairing, side chains, hydrogen
bonds or domain placement. It can overcompact flexible regions or misestimate
turns. The emergency helix has little fold information. Public development
checks exercise the interface and geometry and can overlap the aggregate
statistics sample. They do not estimate performance on unseen structures.
