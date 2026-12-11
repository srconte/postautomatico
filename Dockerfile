FROM python:3.13-slim
RUN apt-get update && apt-get install -y --no-install-recommends ffmpeg tzdata \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV DIR_DADOS=/app/data PYTHONUNBUFFERED=1 TZ=America/Sao_Paulo
EXPOSE 8000
CMD ["python", "-m", "e10post", "servidor"]
