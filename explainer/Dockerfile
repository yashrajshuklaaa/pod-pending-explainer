FROM python:3.12-slim
COPY requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt
COPY explainer.py diagnose.py lifecycle.py contract.py cli.py controller.py /app/
USER 65534
CMD ["python", "-u", "/app/controller.py"]
