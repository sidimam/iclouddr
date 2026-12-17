"""Prove della 0.4.7: un 503 di Apple all'avvio dell'accesso non cancella la password e dirada i tentativi. Dati SINTETICI.
La prova con la CLI vera di icloudpy (`icloud`, cmdline.main) gira solo nell'immagine; altrove si salta."""
import json, os, subprocess, sys, tempfile, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "sitecustomize.py")


def _ns(stato):
    os.environ["ICLOUDDR_ACCESSO_STATO"] = stato
    ns = {"__name__": "sitecustomize_prova"}
    exec(open(SC).read(), ns)
    return ns


class ICloudPyAPIResponseException(Exception):   # stessi nomi e attributi di icloudpy.exceptions
    def __init__(self, reason, code=None):
        self.reason, self.code = reason, code
        super().__init__(f"{reason} ({code})" if code else reason)


class ICloudPyFailedLoginException(Exception):
    pass


def login_err(msg, code):
    inner = ICloudPyAPIResponseException("Service Temporarily Unavailable" if code == 503 else "x", code)
    try:
        raise ICloudPyFailedLoginException(msg, inner) from inner
    except ICloudPyFailedLoginException as e:
        return e


class Classificazione(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(); self.n = _ns(os.path.join(self.d, "accesso-apple.json"))

    def test_503_srp_e_servizio(self):
        e = login_err("Failed to initiate srp authentication.", 503)
        self.assertEqual(self.n["accesso_codice"](e), 503)
        self.assertTrue(self.n["errore_servizio"](e))
        self.assertFalse(self.n["credenziali_rifiutate"](e))

    def test_password_sbagliata_non_e_servizio(self):
        e = login_err("Invalid email/password combination.", 401)
        self.assertTrue(self.n["credenziali_rifiutate"](e))
        self.assertFalse(self.n["errore_servizio"](e))

    def test_altri_casi(self):
        f = self.n["errore_servizio"]
        self.assertTrue(f(login_err("Failed to initiate srp authentication.", 421)))
        self.assertTrue(f(login_err("Invalid email/password combination.", 500)))   # 5xx anche al completamento
        self.assertTrue(f(ICloudPyFailedLoginException("Failed to initiate srp authentication.")))   # senza codice
        self.assertTrue(f(ICloudPyAPIResponseException("Service Unavailable", 503)))
        self.assertFalse(f(ICloudPyAPIResponseException("Bad Request", 400)))
        self.assertFalse(f(ValueError("altro")))

    def test_attesa_raddoppia_fino_a_sei_ore(self):
        a = self.n["accesso_attesa"]
        self.assertEqual([a(i) for i in range(1, 7)], [1800, 3600, 7200, 14400, 21600, 21600])

    def test_stato_si_accumula_e_si_pulisce(self):
        e = login_err("Failed to initiate srp authentication.", 503)
        s1 = self.n["accesso_segna"](e, now=1000.0)
        s2 = self.n["accesso_segna"](e, now=5000.0)
        self.assertEqual((s2["dal"], s2["ultimo"], s2["tentativi"], s2["codice"]), (1000.0, 5000.0, 2, 503))
        self.assertEqual(s2["prossimo"], 5000.0 + 3600)
        with open(self.n["ACCESSO_STATO"]) as f:
            self.assertEqual(json.load(f)["tentativi"], 2)
        self.assertEqual(s1["tentativi"], 1)
        self.n["accesso_pulisci"]()
        self.assertFalse(os.path.exists(self.n["ACCESSO_STATO"]))


class CicloSync(unittest.TestCase):
    """_handle_auth_transport_error avvolto: con un 503 l'attesa minima sale con i tentativi e poi torna com'era."""

    def test_attesa_nel_giro(self):
        d = tempfile.mkdtemp(); n = _ns(os.path.join(d, "accesso-apple.json"))
        import types
        m = types.SimpleNamespace(_AUTH_BACKOFF_FLOOR_SEC=1800)
        visto = []
        m._handle_auth_transport_error = lambda config, username, sync_state, error: visto.append(m._AUTH_BACKOFF_FLOOR_SEC) or True
        m._authenticate_and_get_api = lambda *a, **k: "api"
        n["_WRAP2"]["src.sync"](m)   # lo stesso avvolgimento che il finder applica a src.sync nell'immagine
        e = login_err("Failed to initiate srp authentication.", 503)
        for _ in range(4):
            m._handle_auth_transport_error({}, "x@example.com", None, e)
        self.assertEqual(visto, [1800, 3600, 7200, 14400])
        self.assertEqual(m._AUTH_BACKOFF_FLOOR_SEC, 1800)
        m._handle_auth_transport_error({}, "x@example.com", None, login_err("Invalid email/password combination.", 401))
        self.assertEqual(visto[-1], 1800)   # password sbagliata: attesa normale
        self.assertEqual(m._authenticate_and_get_api(), "api")
        self.assertFalse(os.path.exists(os.path.join(d, "accesso-apple.json")))   # Apple ha risposto: stato tolto


PROVA_CLI = r'''
import os, sys, sysconfig, site
site.addsitedir(sysconfig.get_paths()["purelib"])
exec(open(sys.argv[1]).read())
import keyring
from keyrings.alt.file import PlaintextKeyring
keyring.set_keyring(PlaintextKeyring())
U = "prova@example.com"
keyring.set_password("icloudpy://icloud-password", U, "segreta-di-prova")
import requests, requests.sessions
from requests.models import Response
def finta(self, method, url, **kw):
    r = Response(); r.status_code = 503; r.reason = "Service Temporarily Unavailable"; r.url = url
    r.headers["Content-Type"] = "text/html"; r._content = b"<html>503</html>"; return r
requests.sessions.Session.request = finta
from icloudpy import cmdline
try:
    cmdline.main(["--username", U, "--session-directory", sys.argv[2]])
    print("USCITA=0")
except SystemExit as e:
    print("USCITA=%s" % e.code)
print("PASSWORD=%s" % (keyring.get_password("icloudpy://icloud-password", U) == "segreta-di-prova"))
'''


@unittest.skipUnless(os.path.isdir("/app/src"), "solo nell'immagine di iclouddr")
class CliVera(unittest.TestCase):
    def test_503_lascia_la_password(self):
        d = tempfile.mkdtemp()
        env = dict(os.environ, XDG_DATA_HOME=d, HOME=d, ICLOUDDR_ACCESSO_STATO=os.path.join(d, "accesso-apple.json"),
                   ICLOUDDR_HTTP_TIMEOUT="5,5")
        p = os.path.join(d, "prova.py"); open(p, "w").write(PROVA_CLI)
        sess = os.path.join(d, "sess"); os.makedirs(sess)
        r = subprocess.run([sys.executable, "-S", p, SC, sess], env=env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)
        out = r.stdout + r.stderr
        self.assertIn("USCITA=75", out, out[-1500:])
        self.assertIn("PASSWORD=True", out, out[-1500:])
        self.assertIn("Apple al momento rifiuta l'accesso", out)
        self.assertNotIn("Enter iCloud password", out)
        with open(os.path.join(d, "accesso-apple.json")) as f:
            st = json.load(f)
        self.assertEqual((st["tentativi"], st["codice"]), (1, 503))


if __name__ == "__main__":
    unittest.main()
