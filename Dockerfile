# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Étape 1 : build du frontend React/Vite -> /frontend/dist
# ---------------------------------------------------------------------------
FROM node:20-alpine AS frontend
WORKDIR /frontend

# Installe les dépendances (cache des couches sur le manifest).
COPY frontend/package.json frontend/package-lock.json* ./
RUN npm ci

# Build statique.
COPY frontend/ ./
RUN npm run build

# ---------------------------------------------------------------------------
# Étape 2 : runtime Python (backend FastAPI + frontend statique)
# ---------------------------------------------------------------------------
FROM python:3.12-slim AS runtime
WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    PYTHONPATH=/app

# Police TrueType pour le texte gravé (DejaVu). --no-install-recommends = léger.
RUN apt-get update \
    && apt-get install -y --no-install-recommends fonts-dejavu-core \
    && rm -rf /var/lib/apt/lists/*

# Code applicatif backend. Copié AVANT `pip install .` pour que setuptools
# trouve le paquet `app`. Avec PYTHONPATH=/app, ce code source (qui contient
# materials.json et, plus bas, dist) prime sur la copie site-packages au runtime.
COPY backend/pyproject.toml ./
COPY backend/app ./app
RUN pip install --upgrade pip && pip install .

# Frontend buildé, servi en statique par FastAPI (=> /app/dist).
COPY --from=frontend /frontend/dist ./dist

# Volume de données persistant (presets custom, jobs).
RUN mkdir -p /data
VOLUME ["/data"]

EXPOSE 8200

# Vérifie la santé de l'API.
HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request,sys; sys.exit(0) if urllib.request.urlopen('http://localhost:8200/api/health').status==200 else sys.exit(1)"

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8200"]
