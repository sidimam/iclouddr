"""Prove della 0.4.4 (punto 7 dell'audit): nomi di file dal cloud che non escono dalla cartella. Dati SINTETICI.
La parte con i moduli veri di mandarons/icloud-drive gira solo nell'immagine (/app/src); altrove si salta."""
import os, subprocess, sys, unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SC = os.path.join(ROOT, "sitecustomize.py")


def _ns():
    ns = {"__name__": "sitecustomize_prova"}
    exec(open(SC).read(), ns)
    return ns


class TestNomeSicuro(unittest.TestCase):
    def test_nomi(self):
        n = _ns()["nome_sicuro"]
        self.assertEqual(n("Documento%20finale.pdf"), "Documento finale.pdf")
        self.assertEqual(n("..%2F..%2F..%2Fappdata%2Fx"), "..∕..∕..∕appdata∕x")
        self.assertEqual(n("a%2Fb.txt"), "a∕b.txt")
        self.assertEqual(n("a/b"), "a∕b")
        self.assertEqual(n(".."), "_..")
        self.assertEqual(n("%2E%2E"), "_..")
        self.assertEqual(n("."), "_.")
        self.assertEqual(n("ok%00.txt"), "ok.txt")
        self.assertEqual(n("caffè.txt"), "caffè.txt")
        for x in ("..%2F..%2Fx", "a%2F..%2F..%2Fb", "%2E%2E"):
            p = os.path.normpath(os.path.join("/icloud/drive/Persona", n(x)))
            self.assertTrue(p.startswith("/icloud/drive/Persona/"), (x, p))

    @unittest.skipUnless(os.path.isdir("/app/src"), "solo nell'immagine di iclouddr")
    def test_moduli_di_mandarons(self):
        # -S: senza il sitecustomize già installato nell'immagine (la versione da provare è questa del repository)
        code = ("import sys, site, sysconfig; site.addsitedir(sysconfig.get_paths()['purelib']); sys.path.insert(0, '/app')\n"
                f"exec(open({SC!r}).read())\n"
                "import importlib\n"
                "for m in ('src.drive_folder_processing', 'src.drive_parallel_download', 'src.sync_drive', 'src.photo_path_utils', 'src.migration_check'):\n"
                "    mod = importlib.import_module(m)\n"
                "    assert mod.unquote('..%2Fx') == '..\\u2215x', m\n"
                "print('ok')\n")
        os.makedirs("/config", exist_ok=True)   # il logger di mandarons scrive /config/icloud.log
        r = subprocess.run([sys.executable, "-S", "-c", code], capture_output=True, text=True, cwd="/app", timeout=120)
        self.assertEqual(r.stdout.strip().splitlines()[-1:], ["ok"], r.stderr[-1500:])


if __name__ == "__main__":
    unittest.main()
