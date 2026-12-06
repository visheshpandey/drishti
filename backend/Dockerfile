FROM python:3.12-slim
ARG WITH_GEO=0
ARG WITH_PDF=1
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 CACHE_DIR=/data/cache
WORKDIR /app
# Evidence-pack PDFs (WeasyPrint): Pango/HarfBuzz for Devanagari shaping + Noto fonts
RUN if [ "$WITH_PDF" = "1" ]; then apt-get update \
 && apt-get install -y --no-install-recommends libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b fonts-noto-core \
 && rm -rf /var/lib/apt/lists/*; fi
COPY requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt \
 && if [ "$WITH_GEO" = "1" ]; then pip install --no-cache-dir -r requirements-geo.txt; fi \
 && if [ "$WITH_PDF" = "1" ]; then pip install --no-cache-dir -r requirements-pdf.txt; fi
COPY app ./app
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
