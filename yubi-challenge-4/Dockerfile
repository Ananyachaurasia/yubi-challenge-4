FROM python:3.12.7-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONPATH=/app/src PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
# Default: end-to-end demo on 20,000 simulated calls (about 5-15 s). Override for tests / bench:
#   docker run --rm IMG python -m pytest -q      |   docker run --rm IMG python -m voiceaudit.cli bench
CMD ["python", "-m", "voiceaudit.cli", "demo"]
