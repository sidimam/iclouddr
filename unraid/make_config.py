#!/usr/bin/env python3
"""Configurazione unica dei container iclouddr: genera config.yaml con le stesse impostazioni per tutti.

Uso: make_config.py <container> <Persona> <apple_id> [--ignore CARTELLA]… [--shared-library SharedSync-… [--shared-dest NOME]]
  --ignore          cartella di iCloud Drive da non scaricare (ripetibile), per esempio una cartella condivisa che scarica già
                    un'altra persona, o una cartella che hai già sul NAS
  --shared-library  scarica anche una libreria foto condivisa (id SharedSync-…), nella cartella --shared-dest (predefinita
                    «condivisa»): basta che la scarichi una sola persona, gli altri ne avrebbero una copia in più
  --famiglia ID     come --shared-library ID --shared-dest famiglia (compatibilità con le versioni fino alla 0.2.13)
Il container monta /icloud/drive, /icloud/photos/personale/all (e /icloud/photos/<shared-dest>/all con la libreria condivisa).
Lo stesso testo è in iCloud Control (gui/iclouddr_config.py), che lo usa per le persone nuove; dalla 0.2.14 lo usa anche
l'avvio del container se manca /config/config.yaml e c'è la variabile APPLE_ID.
"""
import sys


def make(container, person, apple_id, ignore=(), shared_library="", shared_dest="condivisa"):
    ign = [x for x in (ignore or ()) if x]
    ignore_txt = ("  ignore:\n" + "".join(f'    - "{x}"\n' for x in ign)) if ign else ""
    libs = "      - PrimarySync\n" + (f"      - {shared_library}\n" if shared_library else "")
    shared_txt = f"    SharedLibrary: {shared_dest}\n" if shared_library else ""
    return f'''# {container} — iCloud di {person} (sidimam/iclouddr: mandarons/icloud-drive + modulo PIM). Generato da make_config.py:
# configurazione identica per tutti, tranne i dati condivisi scaricati da una sola persona.
app:
  logger:
    level: "info"
    filename: "/config/icloud.log"
  credentials:
    username: "{apple_id}"
    retry_login_interval: 600
  root: "/icloud"
  region: global
  max_threads: 4
  web_ui:
    enabled: false
    host: "0.0.0.0"
    port: 8080
drive:
  destination: "drive"
  remove_obsolete: false
  sync_interval: 1800
  request_timeout: 60
{ignore_txt}photos:
  destination: "photos"
  sync_interval: 3600
  remove_obsolete: false
  request_timeout: 60
  all_albums: false
  folder_format: "%Y/%m"
  filename_format: simple
  library_destinations:
    PrimarySync: personale
{shared_txt}  filters:
    libraries:
{libs}    file_sizes:
      - "original"
      - "live_video_original"
      - "original_alt"
'''


def main(argv):
    pos, ignore, shared, dest = [], [], "", "condivisa"
    it = iter(argv)
    for a in it:
        if a == "--ignore": ignore.append(next(it, ""))
        elif a == "--shared-library": shared = next(it, "")
        elif a == "--shared-dest": dest = next(it, "") or dest
        elif a == "--famiglia": shared, dest = next(it, ""), "famiglia"
        elif a.startswith("--"): raise SystemExit(f"opzione sconosciuta: {a}\n\n{__doc__}")
        else: pos.append(a)
    if len(pos) != 3: raise SystemExit(__doc__)
    sys.stdout.write(make(pos[0], pos[1], pos[2], ignore, shared, dest))


if __name__ == "__main__":
    main(sys.argv[1:])
