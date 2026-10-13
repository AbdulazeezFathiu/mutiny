# mutiny board: a static-data Python service, no dependencies beyond the stdlib.
FROM python:3.12-slim
WORKDIR /app
COPY . /app
ENV PORT=8080 PYTHONUNBUFFERED=1
USER 65534
CMD ["python", "app.py"]
