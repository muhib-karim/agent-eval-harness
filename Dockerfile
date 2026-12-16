# Pinned by digest so a rebuild gets the same base; Dependabot proposes newer digests.
FROM python:3.15-slim@sha256:b70a7fb3e60ceaf202ec9643be7d05cfddd334840ec58c54cda64242d743e41d

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app
COPY . .
RUN pip install --no-cache-dir '.[grade]' \
    && useradd --create-home --uid 10001 evaluator \
    && mkdir -p /app/runs \
    && chown evaluator:evaluator /app/runs

USER evaluator
ENTRYPOINT ["agent-eval"]
CMD ["--help"]
