FROM mambaorg/micromamba:2.5.0@sha256:313021a575cb995a45357e26c48e7979cae278267c28e12c2ecac49c35729c8b AS cad
USER root
WORKDIR /build
COPY worker/ worker/
RUN micromamba create --yes --prefix /opt/cad --override-channels -c conda-forge python=3.12 freecad=26.3 \
    && PYTHONPATH=/opt/cad/lib /opt/cad/bin/python -m worker /build/data/demo \
    && chmod a+rx /build/data/demo

FROM python:3.12-slim-bookworm
WORKDIR /app
COPY plugin/librechat-freecad/server/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY plugin/librechat-freecad/server/ .
COPY --from=cad /build/data /app/data
ENV FREECAD_PLUGIN_DATA=/app/data PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
USER 10001:10001
EXPOSE 8000
CMD ["python", "remote.py"]
