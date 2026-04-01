FROM python:3.11-slim

RUN useradd -m botuser
WORKDIR /app

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY --chown=botuser:botuser . /app
USER botuser

ENV PYTHONPATH=/app/src
CMD ["python", "-m", "trading_bot.main", "--mode", "dashboard"]
