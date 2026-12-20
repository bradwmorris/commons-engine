FROM python:3.12-slim
WORKDIR /app
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY server/engine-requirements.txt /app/
RUN pip install --no-cache-dir -r engine-requirements.txt && mkdir /files && chown 10001:10001 /files
COPY server/ server/
COPY src/ src/
COPY overlay/ overlay/
RUN chmod -R a+rX server src overlay
USER 10001
CMD ["sh","-c","python -m server.engine init && unset CFQ_KEYS && exec python -m server.engine serve"]
