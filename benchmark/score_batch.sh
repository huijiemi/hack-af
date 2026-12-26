#!/bin/sh
set -eu
cd /opt/af
# Only the host verifier writes the reward after checking the complete response.
exec python -B -m evaluator.batch /batch
