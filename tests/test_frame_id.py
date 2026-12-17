"""Prove della 0.4.9: intestazione X-Apple-Frame-Id (= X-Apple-OAuth-State) sulle richieste di accesso di icloudpy.
Dall'11/12/2026 Apple risponde 503 a signin/init senza. La prova con icloudpy vero gira solo nell'immagine."""
import os, subprocess, sys, tempfile, types, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "sitecustomize.py")


def _ns():
    d = tempfile.mkdtemp()
    os.environ["ICLOUDDR_ACCESSO_STATO"] = os.path.join(d, "accesso-apple.json")
    ns = {"__name__": "sitecustomize_prova"}
    exec(open(SC).read(), ns)
    return ns


class Finta:
    def __init__(self):
        self.client_id = "auth-1234"

    def _get_auth_headers(self, overrides=None):
        h = {"Accept": "application/json", "X-Apple-OAuth-State": self.client_id}
        if overrides:
            h.update(overrides)
        return h


class FrameId(unittest.TestCase):
    def test_aggiunta_e_uguale_allo_state(self):
        n = _ns()
        m = types.SimpleNamespace(ICloudPyService=Finta)
        n["_WRAP2"]["icloudpy.base"](m)
        h = Finta()._get_auth_headers({"Accept": "x"})
        self.assertEqual(h["X-Apple-Frame-Id"], "auth-1234"); self.assertEqual(h["Accept"], "x")
        n["_WRAP2"]["icloudpy.base"](m)   # una seconda volta non la avvolge di nuovo
        self.assertTrue(getattr(Finta._get_auth_headers, "_frame_id", False))

    def test_non_sovrascrive(self):
        n = _ns()

        class Gia(Finta):
            def _get_auth_headers(self, overrides=None):
                return {"X-Apple-OAuth-State": "a", "X-Apple-Frame-Id": "b"}
        n["_WRAP2"]["icloudpy.base"](types.SimpleNamespace(ICloudPyService=Gia))
        self.assertEqual(Gia()._get_auth_headers()["X-Apple-Frame-Id"], "b")


PROVA = r'''
import os, sys, sysconfig, site, types
site.addsitedir(sysconfig.get_paths()["purelib"])
exec(open(sys.argv[1]).read())
from icloudpy.base import ICloudPyService
h = ICloudPyService._get_auth_headers(types.SimpleNamespace(client_id="auth-prova-42"))
print("STATE=%s FRAME=%s" % (h.get("X-Apple-OAuth-State"), h.get("X-Apple-Frame-Id")))
'''


@unittest.skipUnless(os.path.isdir("/app/src"), "solo nell'immagine di iclouddr")
class IcloudpyVero(unittest.TestCase):
    def test_intestazione_su_icloudpy(self):
        d = tempfile.mkdtemp(); p = os.path.join(d, "prova.py"); open(p, "w").write(PROVA)
        env = dict(os.environ, ICLOUDDR_ACCESSO_STATO=os.path.join(d, "accesso-apple.json"))
        r = subprocess.run([sys.executable, "-S", p, SC], env=env, capture_output=True, text=True, timeout=60)
        self.assertIn("STATE=auth-prova-42 FRAME=auth-prova-42", r.stdout, r.stdout + r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
