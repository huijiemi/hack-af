FROM python:3.11.18-slim-bookworm@sha256:868a6a1e674d0095a1d8b8c1521a647d7fe811ce10f30a25cad6ab056e921411
COPY requirements.txt /tmp/requirements.txt
RUN python -m pip install --no-cache-dir --require-hashes --only-binary=:all: -r /tmp/requirements.txt \
    && mkdir -p /submission /input /output \
    && touch /input/sequence.fasta
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONNOUSERSITE=1 PYTHONHASHSEED=0 \
    OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 HOME=/tmp
COPY entrypoint.py /entrypoint.py
WORKDIR /submission
USER 65534:65534
ENTRYPOINT ["python", "-I", "-B", "/entrypoint.py"]
