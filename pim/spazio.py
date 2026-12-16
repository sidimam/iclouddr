"""Spazio occupato nel cloud (0.4.6), per la scheda della persona e gli avvisi di iCloud Control.

Simone il 16/12/2026: «integra in icloud control lo stato di occupazione dei vari servizi icloud drive, gdrive, onedrive»
(Google aveva scritto a Sofia «Spazio di archiviazione di Gmail in uso: 78%»). Tutto in sola lettura, con gli accessi che
iclouddr ha già:
- iCloud: storageUsageInfo di Apple con la sessione di note e promemoria (pyicloud la riusa, nessun nuovo accesso). Totale del
  piano, usato (con la famiglia, se il piano è condiviso), uso della persona per tipo (Foto, Backup, Drive, Posta, Messaggi)
  e degli altri familiari. L'IMAP di iCloud Mail non basta: dà il totale del piano ma come usato solo la posta.
- Google (OAuth): Drive API about.storageQuota (permesso drive.readonly, già concesso): lo spazio è unico per Gmail, Drive e Foto.
- Microsoft (OAuth): Graph /me/drive quota (Files.Read, già concesso): lo spazio di OneDrive.
- Altri account con password: IMAP QUOTA, se il server la offre (per Gmail con password è lo spazio di Google).
Le dimensioni sono in byte. Ogni funzione «..._da_json» lavora sui dati già letti, così si prova senza rete."""
import imaplib, re

GOOGLE_ABOUT = "https://www.googleapis.com/drive/v3/about"
GRAPH_DRIVE = "https://graph.microsoft.com/v1.0/me/drive"


def _int(v):
    try:
        return max(int(v or 0), 0)
    except (TypeError, ValueError):
        return 0


def icloud_da_json(d):
    """Risposta di setup/ws/1/storageUsageInfo → {"servizio": "icloud", "usato", "totale", "per_tipo", "famiglia"?, ...}.
    usedStorageInBytes comprende gli altri familiari; storageUsageByMedia è solo della persona."""
    info = d.get("storageUsageInfo") or {}
    out = {"servizio": "icloud", "usato": _int(info.get("usedStorageInBytes")), "totale": _int(info.get("totalStorageInBytes")),
           "per_tipo": [{"chiave": m.get("mediaKey") or "", "nome": m.get("displayLabel") or "", "byte": _int(m.get("usageInBytes"))}
                        for m in d.get("storageUsageByMedia") or [] if _int(m.get("usageInBytes"))]}
    fam = d.get("familyStorageUsageInfo") or {}
    if fam.get("familyMembers"):
        out["famiglia"] = {"byte": _int(fam.get("usageInBytes")),
                           "membri": [{"nome": (x.get("firstName") or x.get("fullName") or "").strip(), "byte": _int(x.get("usageInBytes"))}
                                      for x in fam["familyMembers"]]}
    q = d.get("quotaStatus") or {}
    out["quasi_pieno"], out["pieno"] = bool(q.get("almost-full")), bool(q.get("overQuota"))
    return out


def icloud(api):
    """Con un PyiCloudService già collegato. Serve la risposta intera (la famiglia non sta in api.account.storage)."""
    url = getattr(api.account, "_acc_storage_url", None)
    if url:
        return icloud_da_json(api.session.post(url, params=api.params).json())
    s = api.account.storage   # pyicloud senza l'indirizzo: senza famiglia
    u = s.usage
    return icloud_da_json({"storageUsageInfo": {"usedStorageInBytes": u.used_storage_in_bytes, "totalStorageInBytes": u.total_storage_in_bytes},
                           "storageUsageByMedia": [{"mediaKey": k, "displayLabel": m.label, "usageInBytes": m.usage_in_bytes}
                                                   for k, m in s.usages_by_media.items()]})


def google_da_json(q):
    """about.storageQuota → spazio unico di Google. Senza «limit» lo spazio è illimitato (account di lavoro): totale 0."""
    use, drv, trash = _int(q.get("usage")), _int(q.get("usageInDrive")), _int(q.get("usageInDriveTrash"))
    tipi = [{"chiave": "drive", "byte": max(drv - trash, 0)}, {"chiave": "cestino", "byte": trash},
            {"chiave": "gmail_foto", "byte": max(use - drv, 0)}]
    return {"servizio": "google", "usato": use, "totale": _int(q.get("limit")), "per_tipo": [t for t in tipi if t["byte"]]}


def google(tok):
    import oauth as O
    return google_da_json(O.call(tok, GOOGLE_ABOUT, params={"fields": "storageQuota"}).get("storageQuota") or {})


def onedrive_da_json(d):
    q = d.get("quota") or {}
    used, deleted = _int(q.get("used")), _int(q.get("deleted"))
    tipi = [{"chiave": "onedrive", "byte": max(used - deleted, 0)}, {"chiave": "cestino", "byte": deleted}]
    st = q.get("state") or ""
    return {"servizio": "onedrive", "usato": used, "totale": _int(q.get("total")), "per_tipo": [t for t in tipi if t["byte"]],
            "quasi_pieno": st in ("nearing", "critical"), "pieno": st == "exceeded"}


def onedrive(tok):
    import oauth as O
    return onedrive_da_json(O.call(tok, GRAPH_DRIVE, params={"$select": "quota"}))


def imap_da_risposta(data):
    """Righe di GETQUOTAROOT → STORAGE usato/limite (in KB per l'RFC 2087), o None se il server non lo dice."""
    for r in data or []:
        for x in (r if isinstance(r, list) else [r]):
            s = x.decode("utf-8", "replace") if isinstance(x, bytes) else str(x or "")
            m = re.search(r"\bSTORAGE\s+(\d+)\s+(\d+)", s, re.I)
            if m:
                return {"servizio": "posta", "usato": int(m.group(1)) * 1024, "totale": int(m.group(2)) * 1024, "per_tipo": []}
    return None


def imap(host, port, user, pw):
    m = imaplib.IMAP4_SSL(host, port, timeout=60)
    try:
        m.login(user, pw)
        if "QUOTA" not in m.capabilities:
            return None
        typ, data = m.getquotaroot("INBOX")
        return imap_da_risposta(data) if typ == "OK" else None
    finally:
        try:
            m.logout()
        except Exception:
            pass
