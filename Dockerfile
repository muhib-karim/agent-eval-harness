# Pinned by digest so a rebuild gets the same base; Dependabot proposes newer digests.
FROM python:3.15-slim@sha256:614f36057c9e5cc2d5e0f537d9e6986170e27bc010d05aefe969ab3e11da9f5f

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
