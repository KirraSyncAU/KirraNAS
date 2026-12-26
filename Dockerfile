FROM python:3.12-alpine
# openssl: portal generates its self-signed HTTPS certificate on first start
RUN apk add --no-cache openssl ca-certificates
WORKDIR /app
COPY app.py catalog.json config.example.json ./
COPY assets ./assets
RUN adduser -D kirra && mkdir -p /srv/kirra-apps && chown -R kirra /app /srv
USER kirra
ENV KIRRANAS_APPS_DIR=/srv/kirra-apps
EXPOSE 8768
CMD ["python3", "app.py"]
