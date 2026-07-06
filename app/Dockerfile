FROM python:3.11-slim

WORKDIR /app

# Cache optimizasyonu için önce sadece requirements.txt kopyalanır
COPY requirements.txt /app/

# Sistem paketlerini ve gerekli bağımlılıkları yükle
RUN apt-get update && apt-get install -y git && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir -r requirements.txt

# Uvicorn ve Watchfiles (Docker içi reload performansı için tavsiye edilir)
RUN pip install watchfiles

# Tüm uygulama kodlarını container'ın içine kopyala
# (Böylece volume bind çalışmasa bile imaj tek başına çalışabilir)
COPY . /app/

EXPOSE 8000

# Kod geliştirme aşaması için auto-reload özelliği ile Uvicorn başlatılır.
# run.py içerisinden global_config okunup başlatılacak.
CMD ["python", "run.py"]
