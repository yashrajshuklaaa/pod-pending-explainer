FROM python:3.12-slim
RUN pip install --no-cache-dir kubernetes prometheus-client
COPY explainer.py /app/explainer.py
USER 65534
CMD ["python", "-u", "/app/explainer.py"]
