FROM python:3.13.9-slim
RUN pip install --no-cache-dir discord.py==2.7.1
COPY janitor.py /app/janitor.py
USER 1000:1000
CMD ["python", "-u", "/app/janitor.py"]
