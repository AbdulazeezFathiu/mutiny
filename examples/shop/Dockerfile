# shop service: the demo shop's rules behind a stdlib HTTP API, for Cloud Run.
# Build context is examples/shop; the tests stay out of the image.
FROM python:3.12-slim
WORKDIR /app
COPY shop/ /app/shop/
COPY app.py /app/app.py
# SHOP_COMMIT is set at deploy time (gcloud run deploy --set-env-vars).
ENV PORT=8080 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
USER 65534
CMD ["python", "app.py"]
