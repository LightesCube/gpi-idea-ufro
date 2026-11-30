# Imagen de los componentes propios de GPI (C-02 carga, C-03 avisos y resumen).
# El código se monta como volumen (ver infra/docker-compose.gpi.yml), así que no hace falta reconstruir al editarlo.
FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
ENV PYTHONPATH=/app/src:/app GPI_RAIZ=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=America/Santiago
CMD ["python", "-m", "gpi", "estado"]
