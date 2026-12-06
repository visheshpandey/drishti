# Single-container build: UI + API on port 8000 (Render, Railway, Fly.io, Hugging Face Spaces)
FROM node:22-slim AS web
WORKDIR /web
COPY frontend/package*.json ./
RUN npm ci --no-audit --no-fund || npm install --no-audit --no-fund
COPY frontend/ ./
RUN npm run build

FROM python:3.12-slim
ARG WITH_GEO=0
ARG WITH_PDF=1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CACHE_DIR=/data/cache STATIC_DIR=/app/web PORT=8000
WORKDIR /app
# Evidence-pack PDFs (WeasyPrint): Pango/HarfBuzz for Devanagari shaping + Noto fonts
RUN if [ "$WITH_PDF" = "1" ]; then apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*; fi
COPY backend/requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$WITH_GEO" = "1" ]; then pip install --no-cache-dir -r requirements-geo.txt; fi \
 && if [ "$WITH_PDF" = "1" ]; then pip install --no-cache-dir -r requirements-pdf.txt; fi
COPY backend/app ./app
COPY --from=web /web/dist ./web
EXPOSE 8000
CMD ["sh", "-c", "uvicorn app.main:app --host 0.0.0.0 --port ${PORT}"]
