#!/bin/sh
# Primo accesso Apple (o nuovo accesso dopo un cambio di password) dal terminale di Unraid:
#   docker exec -it <container> accesso-apple
# Chiede la password dell'Apple ID, poi il codice a 6 cifre arrivato sui dispositivi; alla domanda «Save password in
# keyring?» rispondere y (la password resta nel portachiavi del container, in /config, e serve ai rinnovi da iCloud Control).
CONF="${ENV_CONFIG_FILE_PATH:-/config/config.yaml}"
U=$(sed -n 's/^ *username: *"\{0,1\}\([^"]*\)"\{0,1\} *$/\1/p' "$CONF" 2>/dev/null | head -1)
[ -n "$U" ] || { echo "Apple ID non trovato in $CONF (credentials → username)"; exit 1; }
[ -t 0 ] || { echo "Serve un terminale interattivo: docker exec -it <container> accesso-apple"; exit 1; }
echo "Accesso Apple per $U."
echo "1) password dell'Apple ID  2) «Save password in keyring?» → y  3) codice a 6 cifre arrivato sui dispositivi Apple"
su-exec abc icloud --username="$U" --session-directory=/config/session_data
rc=$?
[ $rc -eq 0 ] && echo "Fatto. Riavvia il container (o aspetta fino a 10 minuti) perché iclouddr cominci a scaricare." || echo "Accesso non riuscito (codice $rc): controlla password e codice e riprova."
exit $rc
