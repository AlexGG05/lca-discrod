FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt && useradd --uid 10001 --create-home lca
COPY bot.py config.py portal_sync.py asphalt-union-official-skins.webp asphalt-union-icon.png ./
RUN mkdir /data && chown -R lca:lca /data /app
USER lca
VOLUME ["/data"]
CMD ["python", "bot.py"]
