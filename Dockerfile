FROM python:3.13-slim AS dependencies
WORKDIR /build
COPY requirements.txt .
RUN python -m pip install --disable-pip-version-check --no-cache-dir --only-binary=:all: --prefix=/install -r requirements.txt

FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 DATABASE_URL=sqlite:////data/eks_dashboard.db
WORKDIR /app
RUN groupadd --gid 10001 dashboard \
    && useradd --uid 10001 --gid dashboard --create-home dashboard \
    && install -d -m 0700 -o dashboard -g dashboard /data
COPY --from=dependencies /install /usr/local
COPY *.py ./
COPY static ./static
COPY templates ./templates
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 CMD ["python", "-c", "from urllib.request import ProxyHandler, build_opener; build_opener(ProxyHandler({})).open('http://127.0.0.1:8000/readyz', timeout=3).read()"]
CMD ["python", "-m", "uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1", "--ws", "wsproto"]
