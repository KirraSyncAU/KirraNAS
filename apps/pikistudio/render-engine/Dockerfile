# PikiStudio render engine — Docker image (loopback service for KirraNAS).
# Concept and creation: Arib Mahmud. MIT licence.
FROM python:3.12-slim
RUN apt-get update -qq \
 && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends ffmpeg fonts-dejavu-core \
 && rm -rf /var/lib/apt/lists/*
WORKDIR /opt/pikistudio-render
COPY pikirender.py ./
COPY fonts/Inter-Bold.ttf.b64 ./fonts/
VOLUME ["/var/lib/pikistudio-render"]
EXPOSE 8771
# Bind 0.0.0.0 inside the container; compose publishes loopback only.
CMD ["python3", "pikirender.py", "--serve", "--host", "0.0.0.0", "--port", "8771", \
     "--root", "/srv", "--root", "/mnt", "--root", "/home", \
     "--data-dir", "/var/lib/pikistudio-render"]
