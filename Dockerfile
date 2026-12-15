FROM python:3.12-slim

WORKDIR /code

# Copied on its own so the install step is cached until requirements change.
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
