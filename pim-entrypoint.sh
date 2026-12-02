#!/bin/sh
# Avvia il modulo PIM in background (come l'utente abc dell'immagine originale, con un riavvio se termina) e poi passa
# il controllo, invariato, all'avvio originale di iclouddr. PIM_ENABLED=0 lo spegne del tutto.
CONF="${ENV_CONFIG_FILE_PATH:-/config/config.yaml}"
say(){ echo "$(date '+%Y-%m-%d %H:%M:%S') :: PRIMO AVVIO :: $*"; }
# 0.2.15: questo script è il processo 1 del container. Un processo 1 senza gestore ignora SIGTERM: «docker stop» aspettava
# sempre 10 s e poi uccideva tutto con SIGKILL (Appdata Backup, 2/12/2026: Sofia non si è fermata nemmeno così ed è
# rimasta spenta fino al mattino). Qui l'arresto si fa subito; più sotto, durante il funzionamento, si gira a tutti.
trap 'exit 143' TERM INT

# 0.2.14: primo avvio senza config.yaml. Con APPLE_ID la configurazione si genera da sola (make_config.py, la stessa di
# iCloud Control); senza, il container spiega cosa manca e aspetta, invece di riavviarsi in continuazione.
if [ ! -f "$CONF" ]; then
  if [ -n "${APPLE_ID:-}" ]; then
    mkdir -p "$(dirname "$CONF")"
    make_conf(){   # in una funzione: «set --» cambia solo i suoi argomenti, non il comando passato all'avvio originale
      set --; OLDIFS=$IFS; IFS=','
      for x in ${ICLOUD_IGNORE:-}; do x=$(echo "$x" | sed 's/^ *//; s/ *$//'); [ -n "$x" ] && set -- "$@" --ignore "$x"; done
      IFS=$OLDIFS
      python3 /opt/iclouddr/make_config.py "${HOST_CONTAINERNAME:-${HOSTNAME:-iclouddr}}" "${PERSONA:-$APPLE_ID}" "$APPLE_ID" "$@"
    }
    make_conf > "$CONF.tmp" && mv "$CONF.tmp" "$CONF"
    # senza il mount delle foto la sezione photos scaricherebbe dentro il container: si toglie
    grep -q " /icloud/photos/personale/all " /proc/mounts || sed -i '/^photos:/,$d' "$CONF"
    chown "${PUID:-911}:${PGID:-911}" "$(dirname "$CONF")" "$CONF" 2>/dev/null
    say "config.yaml creato per ${APPLE_ID} in $CONF"
  else
    say "manca $CONF. Due modi per partire:"
    say "  1) crea il container da iCloud Control (procedura guidata o «Nuovo utente»): scrive config.yaml, cartelle e template;"
    say "  2) a mano: imposta la variabile APPLE_ID (e PERSONA, ICLOUD_IGNORE) e riavvia, oppure genera il file con"
    say "     python3 /opt/iclouddr/make_config.py <container> <Persona> <apple_id> > $CONF"
    say "aspetto: controllo ogni 30 secondi"
    while [ ! -f "$CONF" ]; do sleep 30 & wait $!; done   # «& wait»: il segnale di arresto non aspetta la fine di sleep
    say "trovato $CONF, parto"
  fi
fi
# senza sessione Apple il programma originale ritenta l'accesso ogni 10 minuti: qui si dice come fare il primo
if [ -z "$(ls -A /config/session_data 2>/dev/null)" ]; then
  say "nessuna sessione Apple: primo accesso dalla scheda della persona in iCloud Control («Primo accesso Apple»)"
  say "oppure dal terminale di Unraid: docker exec -it ${HOST_CONTAINERNAME:-<container>} accesso-apple  (password, codice a 6 cifre, «y»)"
fi

if [ "${PIM_ENABLED:-1}" != "0" ]; then
  (
    sleep 5   # l'avvio originale sistema UID/GID di abc
    mkdir -p "${PIM_DEST:-/icloud/pim}" && chown abc:users "${PIM_DEST:-/icloud/pim}" 2>/dev/null
    while true; do
      su-exec abc /opt/pim/venv/bin/python /opt/pim/pim.py
      echo "$(date '+%Y-%m-%d %H:%M:%S') :: PIM :: il modulo PIM è terminato, riparte tra 60 s"
      sleep 60
    done
  ) &
fi
# 0.2.11: l'avvio originale fa «chown -R abc:abc /icloud» se /icloud (la cartella del container, non un mount) non è già di
# abc. In un container appena ricreato è di root, quindi il chown scendeva in tutti i mount (foto, documenti, posta):
# cambiava il ctime di ~190.000 file e il watcher di Immich li rimetteva tutti in coda come nuovi. Qui si sistema solo
# la cartella, non ricorsivo: il controllo dell'avvio originale passa e i file restano come sono.
mkdir -p /icloud && chown "${PUID:-911}:${PGID:-911}" /icloud
# 0.2.15: prima qui c'era «exec "$@"», ma l'avvio originale finisce in /app/init.sh, una shell che resta processo 1 e lancia
# python come figlio: SIGTERM non arrivava a nessuno. Ora l'avvio originale gira come figlio; all'arresto (o se termina da
# solo) il segnale va a tutto il gruppo di processi (iCloud Drive/Foto e PIM), si aspetta che escano e si esce con il suo
# codice, così la politica di riavvio del container funziona come prima.
"$@" &
APP=$!
trap 'trap - TERM INT; kill -TERM 0 2>/dev/null' TERM INT
wait "$APP"; RC=$?
trap - TERM INT; kill -TERM 0 2>/dev/null; wait
exit $RC
