FROM python:3.12-slim

WORKDIR /code

# Copied on their own so the install steps are cached until requirements change.
COPY requirements.txt requirements-eval.txt ./
RUN pip install --no-cache-dir -r requirements.txt

# Empty for the app and the MCP server. The eval service sets it to
# requirements-eval.txt, so only that image gets Ragas.
ARG EXTRA_REQUIREMENTS=""
RUN if [ -n "$EXTRA_REQUIREMENTS" ]; then pip install --no-cache-dir -r "$EXTRA_REQUIREMENTS"; fi

COPY . .
