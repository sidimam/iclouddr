"""Gmail e Google con OAuth (0.4.0): posta, Google Drive, calendari e contatti, in sola lettura, senza password per le app.

Cartella dell'account (di solito <persona>/Gmail):
  Posta/[Gmail]/Tutti i messaggi/   la stessa cartella della copia IMAP: i messaggi già scaricati con la password per le app
                                    non si riscaricano (confronto per Message-ID al primo giro); spam e cestino esclusi come
                                    in «Tutti i messaggi»; niente viene mai cancellato
  Google Drive/<percorso>           «Il mio Drive»: Documenti, Fogli, Presentazioni e Disegni esportati in .docx, .xlsx, .pptx,
                                    .pdf; un file cancellato o spostato su Drive resta sul NAS
  Calendario/<calendario>/*.ics     Google Calendar API (sola lettura) convertita in .ics, un file per evento o serie (0.4.2)
  Contatti/default/*.vcf            People API (sola lettura) convertita in .vcf, stessi nomi della copia con CardDAV (0.4.2)
"""
import base64, datetime, hashlib, json, os, re, time, urllib.parse, zoneinfo

import oauth as O
import scrivi as S
import microsoft as M
from microsoft import _state, _save, _ts, inventario

GM = "https://gmail.googleapis.com/gmail/v1/users/me"
DR = "https://www.googleapis.com/drive/v3"
CAL = "https://www.googleapis.com/calendar/v3"
ALL_MAIL = ("Tutti i messaggi", "All Mail", "Alle Nachrichten", "Tous les messages", "Todos", "Todos los mensajes", "Alle berichten")


def _google_pages(tok, url, params, key):
    p = dict(params)
    while True:
        d = O.call(tok, url, params=p)
        for x in d.get(key, []):
            yield x
        if not d.get("nextPageToken"):
            return
        p["pageToken"] = d["nextPageToken"]


# ---- posta -------------------------------------------------------------------------------------------------------------
def _cartella_tutti(dest):
    for dp, dirs, _fs in os.walk(dest):
        if "cur" in dirs and os.path.basename(dp) in ALL_MAIL:
            return os.path.relpath(dp, dest).replace(os.sep, "/")
    return "[Gmail]/Tutti i messaggi"


def mail(acc, base, log, tok):
    dest = os.path.join(base, "Posta")
    os.makedirs(dest, exist_ok=True)
    rel = _cartella_tutti(dest); md = S.maildir(dest, rel)
    sp, st = _state(acc, "google-posta.json"); ids = set(st.get("ids", []))
    tutti = [m["id"] for m in _google_pages(tok, f"{GM}/messages", {"maxResults": 500, "includeSpamTrash": "false"}, "messages")]
    nuovi = [i for i in tutti if i not in ids]
    noti = S.message_ids(md) if (nuovi and not ids and S.conta(md)) else None   # primo giro dopo la copia IMAP
    scritti = 0
    for n, gid in enumerate(nuovi, 1):
        if noti is not None:
            meta = O.call(tok, f"{GM}/messages/{gid}", params={"format": "metadata", "metadataHeaders": "Message-ID"})
            mid = next((h.get("value", "").strip() for h in (meta.get("payload") or {}).get("headers", []) if h.get("name", "").lower() == "message-id"), "")
            if mid and mid in noti:
                ids.add(gid); continue
        m = O.call(tok, f"{GM}/messages/{gid}", params={"format": "raw"})
        raw = base64.urlsafe_b64decode(m["raw"] + "=" * (-len(m["raw"]) % 4))
        S.messaggio(md, gid, raw, int(m.get("internalDate", 0)) / 1000 or None, "UNREAD" not in (m.get("labelIds") or []))
        ids.add(gid); scritti += 1
        if n % 200 == 0:
            st["ids"] = sorted(ids); _save(sp, st)
    st["ids"] = sorted(ids); _save(sp, st)
    inventario(acc, dest, {rel: {"messaggi": len(tutti)}})
    return {"messaggi": S.conta(dest), "nuovi": scritti, "server": len(tutti), "server_completo": True}


# ---- Google Drive ------------------------------------------------------------------------------------------------------
DRIVE_DIR = "Google Drive"
FOLDER = "application/vnd.google-apps.folder"
EXPORT = {"application/vnd.google-apps.document": ("application/vnd.openxmlformats-officedocument.wordprocessingml.document", ".docx"),
          "application/vnd.google-apps.spreadsheet": ("application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", ".xlsx"),
          "application/vnd.google-apps.presentation": ("application/vnd.openxmlformats-officedocument.presentationml.presentation", ".pptx"),
          "application/vnd.google-apps.drawing": ("application/pdf", ".pdf")}


def drive(acc, base, log, tok):
    dest = os.path.join(base, DRIVE_DIR)
    os.makedirs(dest, exist_ok=True)
    sp, st = _state(acc, "google-drive.json"); fatti = st.setdefault("file", {})
    root = O.call(tok, f"{DR}/files/root", params={"fields": "id"})["id"]
    items = {f["id"]: f for f in _google_pages(tok, f"{DR}/files", {"q": "trashed=false", "spaces": "drive", "pageSize": 1000,
             "fields": "nextPageToken,files(id,name,mimeType,parents,md5Checksum,modifiedTime,createdTime,size,quotaBytesUsed,webViewLink)"}, "files")}
    # nomi uguali nella stessa cartella (Drive lo permette): «nome (2).ext» in ordine di id, stabile da un giro all'altro
    nomi = {}
    per_cartella = {}
    for f in sorted(items.values(), key=lambda x: x["id"]):
        n = S.nome(f["name"]) + (EXPORT[f["mimeType"]][1] if f["mimeType"] in EXPORT else "")
        p = (f.get("parents") or [None])[0]
        k = (p, n.lower()); per_cartella[k] = per_cartella.get(k, 0) + 1
        if per_cartella[k] > 1:
            b, e = os.path.splitext(n); n = f"{b} ({per_cartella[k]}){e}"
        nomi[f["id"]] = n

    def parti(fid, depth=0):
        if fid == root:
            return []
        f = items.get(fid)
        if not f or depth > 64:
            return None   # fuori da «Il mio Drive» (condiviso con me): non si scarica
        up = parti((f.get("parents") or [None])[0], depth + 1)
        return None if up is None else up + [nomi[fid]]

    scaricati = spostati = saltati = errori = nfile = 0; primo = ""; avvisi = []
    for fid, f in items.items():
        p = parti(fid)
        if p is None:
            continue
        path = S.dentro(dest, *p); rel = "/".join(p)
        if f["mimeType"] == FOLDER:
            os.makedirs(path, exist_ok=True); continue
        if f["mimeType"].startswith("application/vnd.google-apps.") and f["mimeType"] not in EXPORT:
            saltati += 1; continue   # moduli, siti, mappe, scorciatoie: non sono file
        nfile += 1
        prev = fatti.get(fid) or {}
        if prev.get("t") == f.get("modifiedTime") and prev.get("rel") == rel and os.path.exists(path):
            continue
        if prev.get("t") == f.get("modifiedTime") and prev.get("rel") and prev["rel"] != rel:
            vecchio = S.dentro(dest, *prev["rel"].split("/"))
            if os.path.exists(vecchio) and not os.path.exists(path):
                os.makedirs(os.path.dirname(path), exist_ok=True); os.replace(vecchio, path)
                fatti[fid] = {"t": f.get("modifiedTime"), "rel": rel}; spostati += 1; continue
        try:
            os.makedirs(os.path.dirname(path), exist_ok=True)
            if f["mimeType"] in EXPORT:
                O.scarica(tok, f"{DR}/files/{fid}/export", path, {"mimeType": EXPORT[f["mimeType"]][0]})
            else:
                O.scarica(tok, f"{DR}/files/{fid}", path, {"alt": "media"})
            m = _ts(f.get("modifiedTime"))
            if m:
                os.utime(path, (m, m))
            fatti[fid] = {"t": f.get("modifiedTime"), "rel": rel}; scaricati += 1
        except Exception as e:
            if troppo_grande(e):   # 0.4.3: limite di Google, non un guasto: avviso giallo in iCloud Control con i dettagli del file
                avvisi.append(_avviso(f, p))
            else:
                errori += 1; primo = primo or f"{rel}: {e}"
        if (scaricati + 1) % 100 == 0:
            _save(sp, st)
    _save(sp, st)
    if errori:
        raise RuntimeError(f"{errori} file non scaricati (gli altri sì), per esempio {primo[:200]}"
                           + (f"; altri {len(avvisi)} troppo grandi da esportare" if avvisi else ""))
    out = {"file": nfile, "scaricati": scaricati, "spostati": spostati, "non_file": saltati}
    if avvisi:
        out["avvisi"] = sorted(avvisi, key=lambda a: (a["percorso"].lower(), a["nome"].lower()))[:MAX_AVVISI]
        out["troppo_grandi"] = len(avvisi)
    return out


# 0.4.3: Google esporta i suoi documenti (Documenti, Fogli, Presentazioni) solo fino a 10 MB di file convertito: oltre, l'export
# risponde 403 «This file is too large to be exported» (motivo exportSizeLimitExceeded). Non è un errore del giro né si risolve
# riprovando: il file va diviso o scaricato a mano. Il giro resta riuscito e il file finisce in «avvisi» (nome, percorso nel Drive,
# date, dimensione, link), che iCloud Control mostra come avviso giallo nella campanella.
MAX_AVVISI = 200


def troppo_grande(e):
    t = str(e).lower()
    return getattr(e, "status", None) == 403 and ("too large" in t or "exportsizelimitexceeded" in t)


def _avviso(f, parti_percorso):
    try:
        size = int(f.get("size") or f.get("quotaBytesUsed") or 0) or None
    except (TypeError, ValueError):
        size = None
    return {"tipo": "troppo_grande", "nome": f.get("name", ""), "percorso": "/".join(parti_percorso[:-1]),
            "file": parti_percorso[-1] if parti_percorso else "", "creato": f.get("createdTime"), "modificato": f.get("modifiedTime"),
            "dimensione": size, "formato": EXPORT.get(f.get("mimeType"), ("", ""))[1].lstrip("."), "link": f.get("webViewLink", "")}


# ---- calendari e contatti con le API in sola lettura (0.4.2) -----------------------------------------------------------
# Fino alla 0.4.1 si leggevano con CalDAV e CardDAV di Google, che però accettano solo i permessi di scrittura
# (auth/calendar e auth/carddav): con calendar.readonly e contacts.readonly ogni calendario e la rubrica davano 403
# («insufficient authentication scopes»). Ora: Google Calendar API v3 e People API, convertiti in .ics e .vcf come per
# Outlook. Stessi UID di CalDAV/CardDAV (iCalUID per gli eventi, id della fonte CONTACT per i contatti), quindi stessi
# nomi dei file: passare dalla 0.4.1 non fa sembrare tutto cancellato e riaggiunto.
UTC = datetime.timezone.utc
_PARTSTAT = {"accepted": "ACCEPTED", "declined": "DECLINED", "tentative": "TENTATIVE", "needsAction": "NEEDS-ACTION"}
PERSON_FIELDS = "names,nicknames,emailAddresses,phoneNumbers,addresses,organizations,birthdays,urls,biographies,metadata"


def _when(v, tz):
    """start/end/originalStartTime di Google → parte dopo il nome della proprietà iCalendar (";VALUE=DATE:…", ";TZID=…:…", ":…Z")."""
    v = v or {}
    if v.get("date"):
        return ";VALUE=DATE:" + v["date"].replace("-", "")
    dt = datetime.datetime.fromisoformat(v["dateTime"].replace("Z", "+00:00"))
    z = v.get("timeZone") or tz
    if z:
        try:
            return f";TZID={z}:" + dt.astimezone(zoneinfo.ZoneInfo(z)).strftime("%Y%m%dT%H%M%S")
        except (zoneinfo.ZoneInfoNotFoundError, ValueError):
            pass
    return ":" + dt.astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")


def _stamp(s):
    try:
        return datetime.datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(UTC).strftime("%Y%m%dT%H%M%SZ")
    except (AttributeError, ValueError):
        return datetime.datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")


def _vevent(e, tz, exdates=()):
    L = ["BEGIN:VEVENT", "UID:" + M._esc(e.get("iCalUID") or e["id"]), "DTSTAMP:" + _stamp(e.get("updated")),
         "DTSTART" + _when(e.get("start"), tz)]
    if e.get("end"):
        L.append("DTEND" + _when(e["end"], tz))
    if e.get("originalStartTime"):
        L.append("RECURRENCE-ID" + _when(e["originalStartTime"], tz))
    L.append("SUMMARY:" + M._esc(e.get("summary")))
    for k, n in (("location", "LOCATION"), ("description", "DESCRIPTION")):
        if (e.get(k) or "").strip():
            L.append(n + ":" + M._esc(e[k].strip()[:20000]))
    L += [x for x in e.get("recurrence") or [] if x.split(":", 1)[0].split(";", 1)[0] in ("RRULE", "EXRULE", "RDATE", "EXDATE")]
    L += ["EXDATE" + x for x in exdates]
    if e.get("status") in ("tentative", "cancelled"):
        L.append("STATUS:" + e["status"].upper())
    if e.get("transparency") == "transparent":
        L.append("TRANSP:TRANSPARENT")
    for k, n in (("created", "CREATED"), ("updated", "LAST-MODIFIED")):
        if e.get(k):
            L.append(n + ":" + _stamp(e[k]))
    if e.get("sequence"):
        L.append(f"SEQUENCE:{int(e['sequence'])}")
    org = e.get("organizer") or {}
    if org.get("email"):
        L.append(f"ORGANIZER;CN={M._esc(org.get('displayName') or org['email'])}:mailto:{org['email']}")
    for a in e.get("attendees") or []:
        if a.get("email"):
            L.append(f"ATTENDEE;CN={M._esc(a.get('displayName') or a['email'])};PARTSTAT={_PARTSTAT.get(a.get('responseStatus'), 'NEEDS-ACTION')}:mailto:{a['email']}")
    L.append("END:VEVENT")
    return L


def eventi_ics(events, tz):
    """Eventi di un calendario (singleEvents=false) → un .ics per UID: la serie con le sue eccezioni; le occorrenze
    cancellate diventano EXDATE della serie."""
    serie, ordine, ex = {}, [], {}
    by_id = {e["id"]: e for e in events}
    for e in events:
        if e.get("status") == "cancelled":
            if e.get("recurringEventId") and e.get("originalStartTime"):
                ex.setdefault(e["recurringEventId"], []).append(_when(e["originalStartTime"], (by_id.get(e["recurringEventId"]) or {}).get("start", {}).get("timeZone") or tz))
            continue
        uid = e.get("iCalUID") or (by_id.get(e.get("recurringEventId")) or {}).get("iCalUID") or e["id"]
        e = {**e, "iCalUID": uid}
        if uid not in serie:
            serie[uid] = []; ordine.append(uid)
        serie[uid].append(e)
    out = []
    for uid in ordine:
        evs = sorted(serie[uid], key=lambda x: bool(x.get("recurringEventId")))   # prima la serie, poi le eccezioni
        L = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//sidimam//iclouddr Google Calendar//IT"]
        for e in evs:
            L += _vevent(e, tz, () if e.get("recurringEventId") else ex.get(e["id"], ()))
        L.append("END:VCALENDAR")
        out.append("\r\n".join(M._fold(x) for x in L) + "\r\n")
    return out


def calendari(acc, base, log, tok):
    dest = os.path.join(base, "Calendario"); colls = {}; saltati = []
    for c in _google_pages(tok, f"{CAL}/users/me/calendarList", {"maxResults": 250}, "items"):
        try:
            evs = list(_google_pages(tok, f"{CAL}/calendars/{urllib.parse.quote(c['id'], safe='@')}/events",
                                     {"maxResults": 2500, "singleEvents": "false", "showDeleted": "false"}, "items"))
            items = eventi_ics(evs, c.get("timeZone"))
        except O.HTTPErrore as e:   # un calendario che non si legge non ferma gli altri e non perde nulla
            items = S.esistenti(dest, c["id"], ".ics"); saltati.append(f"{c.get('summary')}: {e}")
        colls[c["id"]] = {"displayname": c.get("summaryOverride") or c.get("summary") or "Calendario",
                          "color": (c["backgroundColor"].upper() + "FF") if re.fullmatch(r"#[0-9a-fA-F]{6}", c.get("backgroundColor") or "") else "",
                          "items": items}
    n, gone = S.raccolte(dest, base, "cal", ".ics", colls)
    return {"eventi": n, "cancellati": gone, "calendari": len(colls), **({"non_letti": saltati} if saltati else {})}


_TEL = {"mobile": "CELL", "home": "HOME", "work": "WORK", "homeFax": "HOME,FAX", "workFax": "WORK,FAX", "main": "VOICE", "pager": "PAGER"}


def _uid_persona(p):
    """L'UID di CardDAV di Google è l'id della fonte CONTACT: così i file restano quelli della copia con CardDAV."""
    for s in (p.get("metadata") or {}).get("sources") or []:
        if s.get("type") == "CONTACT" and s.get("id"):
            return s["id"]
    return p.get("resourceName", "").rsplit("/", 1)[-1].lstrip("c") or hashlib.sha1(json.dumps(p, sort_keys=True).encode()).hexdigest()


def vcard(p):
    v = M._v
    nm = (p.get("names") or [{}])[0]
    mail = [e.get("value") for e in p.get("emailAddresses") or [] if e.get("value")]
    fn = nm.get("displayName") or " ".join(x for x in (nm.get("givenName"), nm.get("familyName")) if x) or (mail[0] if mail else "")
    L = ["BEGIN:VCARD", "VERSION:3.0", "UID:" + v(_uid_persona(p)), "FN:" + v(fn),
         "N:" + ";".join(v(nm.get(k)) for k in ("familyName", "givenName", "middleName", "honorificPrefix", "honorificSuffix"))]
    for n in p.get("nicknames") or []:
        if n.get("value"): L.append("NICKNAME:" + v(n["value"]))
    org = (p.get("organizations") or [{}])[0]
    if org.get("name") or org.get("department"): L.append("ORG:" + v(org.get("name")) + ";" + v(org.get("department")))
    if org.get("title"): L.append("TITLE:" + v(org["title"]))
    for e in p.get("emailAddresses") or []:
        if e.get("value"): L.append("EMAIL;TYPE=INTERNET" + (",HOME" if e.get("type") == "home" else ",WORK" if e.get("type") == "work" else "") + ":" + v(e["value"]))
    for t in p.get("phoneNumbers") or []:
        if t.get("value"): L.append(f"TEL;TYPE={_TEL.get(t.get('type'), 'VOICE')}:" + v(t["value"]))
    for a in p.get("addresses") or []:
        parts = [a.get(k) for k in ("poBox", "extendedAddress", "streetAddress", "city", "region", "postalCode", "country")]
        if any(parts):
            t = {"home": "HOME", "work": "WORK"}.get(a.get("type"), "OTHER")
            L.append(f"ADR;TYPE={t}:" + ";".join(v(x) for x in parts))
    for b in p.get("birthdays") or []:
        d = b.get("date") or {}
        if d.get("month") and d.get("day"):
            L.append("BDAY:" + (f"{d['year']:04d}-{d['month']:02d}-{d['day']:02d}" if d.get("year") else f"--{d['month']:02d}{d['day']:02d}"))
            break
    for u in p.get("urls") or []:
        if u.get("value"): L.append("URL:" + v(u["value"]))
    bio = (p.get("biographies") or [{}])[0].get("value")
    if bio: L.append("NOTE:" + v(bio[:20000]))
    L.append("END:VCARD")
    return "\r\n".join(M._fold(x) for x in L) + "\r\n"


def contatti(acc, base, log, tok):
    persone = _google_pages(tok, "https://people.googleapis.com/v1/people/me/connections",
                            {"personFields": PERSON_FIELDS, "pageSize": 1000, "sortOrder": "LAST_MODIFIED_ASCENDING"}, "connections")
    colls = {"default": {"displayname": "Contatti", "items": [vcard(p) for p in persone]}}
    n, gone = S.raccolte(os.path.join(base, "Contatti"), base, "card", ".vcf", colls)
    return {"contatti": n, "cancellati": gone}
