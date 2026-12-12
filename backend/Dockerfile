FROM python:3.11-slim

WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app ./app

ENV IBVAP_MODE=simulate
ENV DATABASE_URL=postgresql+psycopg2://ibvap:ibvap@db:5432/ibvap

EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
