FROM python:3.12-slim

WORKDIR /app

# Instalar fuentes compatibles con Arial/Liberation y Cairo para renderizado vectorial a 300 DPI
RUN apt-get update && apt-get install -y --no-install-recommends \
    fonts-liberation \
    libcairo2 \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

EXPOSE 8080

CMD ["sh", "-c", "streamlit run app.py --server.port ${PORT:-8080} --server.address 0.0.0.0 --server.headless true"]
