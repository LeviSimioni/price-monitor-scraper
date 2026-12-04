FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Create a non-root user for secure container execution
RUN useradd --create-home --shell /bin/bash scraper

COPY pyproject.toml LICENSE README.md ./
COPY src ./src

RUN pip install --upgrade pip \
    && pip install --no-cache-dir . \
    && mkdir -p /app/data /app/output \
    && chown -R scraper:scraper /app

USER scraper

ENTRYPOINT ["python", "-m", "price_monitor"]
CMD ["run", "--pages", "3", "--export", "all"]
