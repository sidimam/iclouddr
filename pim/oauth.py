"""OAuth 2 per Outlook.com (Microsoft Graph) e Gmail/Google (0.4.0): solo lettura, solo libreria standard.

Il collegamento lo fa iCloud Control (flusso «codice di autorizzazione» con PKCE, consenso della persona nel suo browser) e
scrive nell'account di /config/pim-accounts.json (600):
  "auth": "oauth", "oauth": {"provider": "microsoft"|"google", "client_id": …, "client_secret": …,
                             "refresh_token": …, "connected_at": <epoch>, "account": "<email>"}
Qui si rinnova il token di accesso (un'ora) quando serve. Microsoft cambia il refresh token a ogni rinnovo: quello nuovo va in
/config/pim-state/<id>/oauth.json (600) e vale finché iCloud Control non scrive un collegamento nuovo (connected_at diverso).

Sicurezza:
- il token va solo agli host del fornitore (ALLOWED), solo in https; un «nextLink» o un rinvio verso un altro host non lo
  riceve mai (i rinvii non si seguono con il token: download senza intestazione Authorization);
- token e segreti non finiscono mai nei log né negli errori (gli errori riportano solo stato HTTP e codice del fornitore);
- revoca o scadenza (invalid_grant) → OAuthScaduto con «ricollega»: iCloud Control lo mostra e lo notifica.
"""
import json, os, random, time, urllib.error, urllib.parse, urllib.request

STATE = os.environ.get("PIM_STATE", "/config/pim-state")

TOKEN_URL = {"microsoft": "https://login.microsoftonline.com/consumers/oauth2/v2.0/token",
             "google": "https://oauth2.googleapis.com/token"}
SCOPES = {"microsoft": "offline_access User.Read Mail.Read Files.Read Notes.Read Calendars.Read Contacts.Read",
          "google": "openid email https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/drive.readonly "
                    "https://www.googleapis.com/auth/calendar.readonly https://www.googleapis.com/auth/contacts.readonly"}
ALLOWED = {"microsoft": {"graph.microsoft.com", "login.microsoftonline.com"},
           "google": {"gmail.googleapis.com", "www.googleapis.com", "oauth2.googleapis.com", "apidata.googleusercontent.com",
                      "openidconnect.googleapis.com"}}
UA = "iclouddr-pim"


class OAuthScaduto(RuntimeError):
    """Il fornitore non rinnova più l'accesso (revocato, password cambiata, collegamento scaduto): va ricollegato."""


class HTTPErrore(RuntimeError):
    def __init__(self, status, text):
        super().__init__(text); self.status = status


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *a, **k):
        return None


_OPEN = urllib.request.build_opener(_NoRedirect)
_PLAIN = urllib.request.build_opener()


def _codice(body):
    """Solo il codice d'errore del fornitore, mai il corpo intero (potrebbe ripetere dati della richiesta)."""
    try:
        d = json.loads(body)
        e = d.get("error")
        if isinstance(e, dict):
            return str(e.get("code") or e.get("status") or "")[:80] + (": " + str(e.get("message"))[:160] if e.get("message") else "")
        return str(e or "")[:80] + (": " + str(d.get("error_description"))[:160] if d.get("error_description") else "")
    except (ValueError, AttributeError):
        return ""


def _sleep(s):   # sostituibile nelle prove
    time.sleep(s)


def send(req, opener=None, tries=6):
    """urllib con ripetizioni per 429/5xx (Retry-After, al massimo 120 s). Torna (status, headers, corpo in byte)."""
    for i in range(tries):
        try:
            r = (opener or _OPEN).open(req, timeout=300)
            return r.status, r.headers, r.read()
        except urllib.error.HTTPError as e:
            body = e.read() if hasattr(e, "read") else b""
            if e.code in (301, 302, 303, 307, 308):
                return e.code, e.headers, body
            if e.code in (429, 500, 502, 503, 504) and i < tries - 1:
                ra = e.headers.get("Retry-After") if e.headers else None
                _sleep(min(int(ra) if ra and ra.isdigit() else 2 ** i + random.random(), 120))
                continue
            raise HTTPErrore(e.code, f"HTTP {e.code} {_codice(body.decode('utf-8', 'replace'))}".strip()) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i < tries - 1:
                _sleep(2 ** i); continue
            raise RuntimeError(f"rete: {type(e).__name__}") from None


class Token:
    """Token di accesso di un account collegato con OAuth. Un oggetto per account e per giro."""

    def __init__(self, acc):
        o = acc.get("oauth") or {}
        if acc.get("auth") != "oauth" or not o.get("refresh_token") or o.get("provider") not in TOKEN_URL:
            raise OAuthScaduto("account non collegato con OAuth: collegalo da iCloud Control")
        if not o.get("client_id"):
            raise RuntimeError("manca l'ID client OAuth: impostalo in iCloud Control › Amministrazione")
        self.acc, self.o, self.provider = acc, o, o["provider"]
        self.file = os.path.join(STATE, acc["id"], "oauth.json")
        self.access, self.expires = None, 0
        self.stato = {"provider": self.provider, "connected_at": o.get("connected_at"), "account": o.get("account")}

    def _refresh_token(self):
        try:
            with open(self.file) as f:
                d = json.load(f)
            if d.get("connected_at") == self.o.get("connected_at") and d.get("refresh_token"):
                self.stato["refreshed"] = d.get("refreshed")
                return d["refresh_token"]
        except (FileNotFoundError, ValueError):
            pass
        return self.o["refresh_token"]

    def _salva(self, rt):
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        tmp = self.file + ".tmp"
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            json.dump({"refresh_token": rt, "connected_at": self.o.get("connected_at"), "refreshed": time.time()}, f)
        os.chmod(tmp, 0o600)
        os.replace(tmp, self.file)

    def get(self):
        if self.access and time.time() < self.expires - 120:
            return self.access
        rt = self._refresh_token()
        data = {"client_id": self.o["client_id"], "grant_type": "refresh_token", "refresh_token": rt}
        if self.o.get("client_secret"):
            data["client_secret"] = self.o["client_secret"]
        if self.provider == "microsoft":
            data["scope"] = SCOPES["microsoft"]
        req = urllib.request.Request(TOKEN_URL[self.provider], data=urllib.parse.urlencode(data).encode(),
                                     headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": UA})
        try:
            _st, _h, body = send(req)
        except HTTPErrore as e:
            if e.status in (400, 401) and ("invalid_grant" in str(e) or "unauthorized_client" in str(e) or "invalid_client" in str(e)):
                self.stato.update(ok=False, ricollega=True, error=str(e)[:200], when=time.time())
                msg = ("il segreto client non è più valido: aggiornalo in iCloud Control › Amministrazione" if "invalid_client" in str(e)
                       else "collegamento scaduto o revocato: ricollega l'account da iCloud Control")
                raise OAuthScaduto(msg) from None
            raise
        d = json.loads(body)
        self.access = d["access_token"]
        self.expires = time.time() + int(d.get("expires_in", 3600))
        new_rt = d.get("refresh_token") or rt
        self._salva(new_rt)
        self.stato.update(ok=True, ricollega=False, refreshed=time.time(), error=None)
        if d.get("scope"):
            self.stato["scope"] = d["scope"]
        return self.access


def _host_ok(url, provider):
    u = urllib.parse.urlsplit(url)
    return u.scheme == "https" and (u.hostname or "") in ALLOWED[provider]


def call(tok, url, method="GET", params=None, data=None, headers=None, raw=False):
    """Chiamata autenticata. data: dict (JSON) o bytes. Torna il JSON (o i byte con raw=True).
    Un 3xx torna come {"_location": url} (con raw: ("redirect", url)): il chiamante scarica SENZA token."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    if not _host_ok(url, tok.provider):
        raise RuntimeError(f"indirizzo non ammesso per il token {tok.provider}: {urllib.parse.urlsplit(url).hostname}")
    h = {"Authorization": "Bearer " + tok.get(), "User-Agent": UA, **(headers or {})}
    body = None
    if isinstance(data, (dict, list)):
        body = json.dumps(data).encode(); h.setdefault("Content-Type", "application/json")
    elif data is not None:
        body = data
    req = urllib.request.Request(url, data=body, headers=h, method=method)
    try:
        st, hd, out = send(req)
    except HTTPErrore as e:
        if e.status == 401:   # token rifiutato: un rinnovo e un secondo tentativo
            tok.access = None
            req.headers["Authorization"] = "Bearer " + tok.get()
            st, hd, out = send(req)
        else:
            raise
    if 300 <= st < 400:
        loc = hd.get("Location", "")
        return ("redirect", loc) if raw else {"_location": loc}
    if raw:
        return out
    return json.loads(out) if out.strip() else {}


def download(url, path):
    """Scarica un indirizzo già autorizzato dal fornitore (OneDrive, «downloadUrl»), senza token, in un file temporaneo
    accanto a path e poi al suo posto. Solo https."""
    if urllib.parse.urlsplit(url).scheme != "https":
        raise RuntimeError("download non https rifiutato")
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    tmp = path + ".part"
    for i in range(4):
        try:
            with _PLAIN.open(req, timeout=600) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(tmp, path)
            return
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i == 3:
                try: os.remove(tmp)
                except OSError: pass
                raise RuntimeError(f"download: {type(e).__name__}") from None
            _sleep(2 ** i)


def pages(tok, url, params=None, headers=None, key="value", next_key="@odata.nextLink"):
    """Pagine di un elenco (Graph: value + @odata.nextLink; Google: passare key e next_key=None e gestire pageToken)."""
    d = call(tok, url, params=params, headers=headers)
    while True:
        for x in d.get(key, []):
            yield x
        nxt = d.get(next_key) if next_key else None
        if not nxt:
            return
        d = call(tok, nxt, headers=headers)


def scarica(tok, url, path, params=None):
    """Download autenticato a flusso (file grandi di Google Drive): stesso controllo dell'host di call(); un rinvio si segue
    senza token. Scrive in path.part e poi al suo posto."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode(params)
    if not _host_ok(url, tok.provider):
        raise RuntimeError(f"indirizzo non ammesso per il token {tok.provider}: {urllib.parse.urlsplit(url).hostname}")
    tmp = path + ".part"
    for i in range(6):
        req = urllib.request.Request(url, headers={"Authorization": "Bearer " + tok.get(), "User-Agent": UA})
        try:
            with _OPEN.open(req, timeout=600) as r, open(tmp, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            os.replace(tmp, path)
            return
        except urllib.error.HTTPError as e:
            body = e.read() if hasattr(e, "read") else b""
            if e.code in (301, 302, 303, 307, 308) and e.headers.get("Location"):
                return download(e.headers["Location"], path)
            if e.code == 401 and i == 0:
                tok.access = None; continue
            if e.code in (429, 500, 502, 503, 504) and i < 5:
                ra = e.headers.get("Retry-After") if e.headers else None
                _sleep(min(int(ra) if ra and ra.isdigit() else 2 ** i, 120)); continue
            raise HTTPErrore(e.code, f"HTTP {e.code} {_codice(body.decode('utf-8', 'replace'))}".strip()) from None
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            if i < 5:
                _sleep(2 ** i); continue
            raise RuntimeError(f"rete: {type(e).__name__}") from None
        finally:
            if os.path.exists(tmp):
                try: os.remove(tmp)
                except OSError: pass
