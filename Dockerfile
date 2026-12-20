FROM python:3.12-alpine
WORKDIR /app
COPY app.py config.example.json ./
COPY assets ./assets
RUN adduser -D kirra && chown -R kirra /app
USER kirra
EXPOSE 8768
CMD ["python3", "app.py"]
