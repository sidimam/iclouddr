# iclouddr: mandarons/icloud-drive (Drive e Foto, invariato) + modulo PIM (note e promemoria; poi posta, calendario,
# contatti). Il programma originale si avvia come sempre; il PIM gira accanto come processo separato e, se si guasta,
# Drive e Foto continuano. Versione di partenza fissata per digest: gli aggiornamenti si provano prima (vedi README).
ARG BASE=mandarons/icloud-drive:2.4.0@sha256:023124ef89a962c86f9798fdc3761d22f9e9e98b252cadccfd8d02dfcca20b7a
FROM ${BASE}
LABEL org.opencontainers.image.source="https://github.com/sidimam/iclouddr" \
      org.opencontainers.image.description="mandarons/icloud-drive + modulo PIM (note, promemoria) per Unraid"
# Ambiente Python separato da quello di iclouddr: un aggiornamento dell'uno non rompe le librerie dell'altro.
# 0.3.2: apk upgrade = ultime correzioni di sicurezza di Alpine sopra la base (busybox, OpenSSL…), a ogni build.
RUN apk upgrade --no-cache \
 && apk add --no-cache isync \
 && python3 -m venv /opt/pim/venv \
 && /opt/pim/venv/bin/pip install --no-cache-dir --upgrade pip \
 && /opt/pim/venv/bin/pip install --no-cache-dir pyicloud==2026.11.2 vdirsyncer==0.21.0 \
 && /opt/pim/venv/bin/python -c "import pyicloud.services.notes, pyicloud.services.reminders" \
 && mbsync --version && /opt/pim/venv/bin/vdirsyncer --version
COPY pim/ /opt/pim/
# attesa massima predefinita sulle richieste HTTP del programma originale (vedi sitecustomize.py); il PIM ha il suo ambiente
COPY sitecustomize.py /usr/local/lib/python3.14/site-packages/sitecustomize.py
COPY pim-entrypoint.sh /usr/local/bin/pim-entrypoint.sh
# 0.2.14: primo avvio senza config.yaml (APPLE_ID → config generata) e primo accesso Apple dal terminale (accesso-apple)
COPY unraid/make_config.py /opt/iclouddr/make_config.py
COPY accesso-apple.sh /usr/local/bin/accesso-apple
RUN chmod 755 /usr/local/bin/pim-entrypoint.sh /usr/local/bin/accesso-apple
ENTRYPOINT ["/usr/local/bin/pim-entrypoint.sh"]
CMD ["/usr/local/bin/docker-entrypoint.sh"]
