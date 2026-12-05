"""Prove della 0.3.0: ciò che il cloud cancella va da parte (cancellati.py) e l'elenco di Drive/Foto dice se è completo.
Si lanciano dal Mac o dal container con:  python3 -m unittest discover -s tests"""
import gzip, json, os, subprocess, sys, tempfile, textwrap, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pim"))
import cancellati as C  # noqa: E402


def w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


class Note(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.out = os.path.join(self.t, "Note")
        w(os.path.join(self.out, "Casa", "Spesa.html"), '<img src="_allegati/foto%20uno.jpg">')
        w(os.path.join(self.out, "Casa", "_allegati", "foto uno.jpg"), "JPG")
        w(os.path.join(self.out, "Casa", "Tenere.html"), "x")
        w(os.path.join(self.out, "indice.json"), json.dumps({"note": [
            {"id": "A1", "title": "Spesa", "folder": "Casa", "file": "Casa/Spesa.html"},
            {"id": "B2", "title": "Tenere", "folder": "Casa", "file": "Casa/Tenere.html"}]}))

    def test_nota_cancellata_va_da_parte_con_allegati(self):
        n = C.notes_removed(self.out, {"B2"}, self.t, now=1764900000)
        self.assertEqual(n, 1)
        lots = os.path.join(self.t, C.DIRNAME, "note")
        (lot,) = os.listdir(lots)
        m = json.load(open(os.path.join(lots, lot, "manifest.json")))
        it = m["elementi"][0]
        self.assertEqual(it["orig"], "Note/Casa/Spesa.html")
        self.assertEqual(it["id"], "A1")
        self.assertTrue(os.path.exists(os.path.join(lots, lot, it["file"])))
        self.assertEqual(len(it["allegati"]), 1)
        self.assertTrue(os.path.exists(os.path.join(self.out, "Casa", "_allegati", "foto uno.jpg")))  # copia, non spostato
        self.assertTrue(os.path.exists(os.path.join(self.out, "Casa", "Tenere.html")))
        self.assertEqual(C.pending(self.t), {"note": 1})

    def test_elenco_vuoto_non_tocca_nulla(self):
        with self.assertRaises(C.ElencoSospetto):
            C.notes_removed(self.out, set(), self.t)
        self.assertTrue(os.path.exists(os.path.join(self.out, "Casa", "Spesa.html")))
        self.assertFalse(os.path.exists(os.path.join(self.t, C.DIRNAME)))

    def test_niente_cancellato_niente_cartelle(self):
        self.assertEqual(C.notes_removed(self.out, {"A1", "B2"}, self.t), 0)
        self.assertFalse(os.path.exists(os.path.join(self.t, C.DIRNAME)))


class Promemoria(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.out = os.path.join(self.t, "Promemoria")
        w(os.path.join(self.out, "Casa.json"), json.dumps({"lista": "Casa", "id": "L1", "colore": "#ff2968", "promemoria": [
            {"id": "r1", "title": "Latte"}, {"id": "r2", "title": "Pane"}, {"id": "r3", "title": "Spostato"}]}))
        w(os.path.join(self.out, "Casa.md"), "# Casa")
        w(os.path.join(self.out, "Vuota.json"), json.dumps({"lista": "Vuota", "id": "L2", "promemoria": []}))
        w(os.path.join(self.out, "Vecchio nome.json"), json.dumps({"lista": "Vecchio nome", "id": "L3", "promemoria": []}))

    def test_promemoria_e_liste(self):
        new = {"Casa": {"id": "L1", "ids": {"r1"}}, "Lavoro": {"id": "L9", "ids": {"r3"}},
               "Nuovo nome": {"id": "L3", "ids": set()}}
        n = C.reminders_removed(self.out, new, self.t)
        self.assertEqual(n, 2)   # r2 (cancellato) + lista Vuota; r3 spostato, L3 rinominata
        m = json.load(open(os.path.join(self.t, C.DIRNAME, "promemoria",
                                        os.listdir(os.path.join(self.t, C.DIRNAME, "promemoria"))[0], "manifest.json")))
        tit = sorted((e.get("tipo"), e.get("titolo")) for e in m["elementi"])
        self.assertEqual(tit, [("lista", "Vuota"), ("promemoria", "Pane")])
        self.assertFalse(os.path.exists(os.path.join(self.out, "Vuota.json")))
        self.assertFalse(os.path.exists(os.path.join(self.out, "Vecchio nome.json")))
        self.assertTrue(os.path.exists(os.path.join(self.out, "Casa.json")))   # la riscrive l'esportazione

    def test_nessuna_lista_dal_cloud(self):
        with self.assertRaises(C.ElencoSospetto):
            C.reminders_removed(self.out, {}, self.t)


class Vdir(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.dest = os.path.join(self.t, "Contatti")
        w(os.path.join(self.dest, "card", "displayname"), "Rubrica")
        w(os.path.join(self.dest, "card", "a.vcf"), "BEGIN:VCARD\nFN:Anna Rossi\nEND:VCARD\n")
        w(os.path.join(self.dest, "card", "b.vcf"), "BEGIN:VCARD\nFN:Bruno\nEND:VCARD\n")

    def _sync(self):   # quello che fa vdirsyncer: b cancellato dal server, a riscritto con un file nuovo
        os.remove(os.path.join(self.dest, "card", "b.vcf"))
        tmp = os.path.join(self.dest, "card", ".a.tmp")
        w(tmp, "BEGIN:VCARD\nFN:Anna Rossi Bianchi\nEND:VCARD\n")
        os.replace(tmp, os.path.join(self.dest, "card", "a.vcf"))

    def test_cancellato_dal_server(self):
        snap = C.snapshot(self.dest, self.t, "card", ".vcf")
        self._sync()
        n = C.after_sync(self.dest, self.t, "card", ".vcf", snap, ok=True)
        self.assertEqual(n, 1)
        self.assertFalse(os.path.exists(snap))
        lotd = os.path.join(self.t, C.DIRNAME, "contatti")
        (lot,) = os.listdir(lotd)
        m = json.load(open(os.path.join(lotd, lot, "manifest.json")))
        self.assertEqual(m["elementi"][0]["titolo"], "Bruno")
        self.assertEqual(m["elementi"][0]["raccolta"], "Rubrica")
        self.assertEqual(m["elementi"][0]["orig"], "Contatti/card/b.vcf")
        self.assertIn("Bianchi", open(os.path.join(self.dest, "card", "a.vcf")).read())

    def test_giro_fallito_non_conclude(self):
        snap = C.snapshot(self.dest, self.t, "card", ".vcf")
        self._sync()
        self.assertEqual(C.after_sync(self.dest, self.t, "card", ".vcf", snap, ok=False), 0)
        self.assertFalse(os.path.exists(os.path.join(self.t, C.DIRNAME, "contatti")))


FAKE_SRC = {
    "src/__init__.py": "",
    "src/drive_parallel_download.py": """
def collect_file_for_download(item, destination_path, filters, ignore, files, config=None):
    if item.name == 'rotto': raise ValueError('nome illeggibile')
    import os; files.add(os.path.join(destination_path, item.name)); return None
""",
    "src/drive_sync_directory.py": """
from src.drive_parallel_download import collect_file_for_download
def _process_folder_item(item, destination_path, files):
    try:
        sync_directory(item, destination_path + '/' + item.name, files)
    except Exception:
        pass   # come mandarons: cartella saltata in silenzio
def sync_directory(drive, destination_path, files):
    for it in drive.get_children():
        if it.kind == 'folder':
            _process_folder_item(it, destination_path, files)
        else:
            try: collect_file_for_download(it, destination_path, None, None, files)
            except Exception: pass
    return files
""",
    "src/sync_drive.py": """
from src import drive_sync_directory
def sync_drive(config, drive):
    files = set()
    try:
        drive_sync_directory.sync_directory(drive, '/icloud/drive', files)
    except Exception:
        files.add('/icloud/drive')   # radice illeggibile: elenco quasi vuoto, ma scritto
    return files
""",
    "icloudpy/__init__.py": "", "icloudpy/services/__init__.py": "",
    "icloudpy/services/drive.py": """
import datetime
class DriveNode:
    def __init__(self, name, kind='folder', children=(), fail=False, size=None):
        self.name, self.kind, self.children, self.fail, self.size = name, kind, list(children), fail, size
        self.date_modified = datetime.datetime(2026, 12, 1)
    def get_children(self):
        if self.fail: raise KeyError('No items in folder')
        return self.children
""",
}


class ElencoDrive(unittest.TestCase):
    def run_case(self, fail, root_fail=False):
        t = tempfile.mkdtemp()
        for rel, txt in FAKE_SRC.items():
            w(os.path.join(t, rel), textwrap.dedent(txt))
        prog = textwrap.dedent(f"""
            import sys; sys.path.insert(0, {t!r})
            exec(open({os.path.join(ROOT, 'sitecustomize.py')!r}).read())
            from icloudpy.services.drive import DriveNode as N
            from src import sync_drive
            root = N('root', children=[N('a.txt', 'file', size=3), N('Lavoro', fail={fail!r}, children=[N('b.txt', 'file')]),
                                       N('rotto', 'file')], fail={root_fail!r})
            sync_drive.sync_drive({{'drive': {{'ignore': ['Home']}}}}, root)
        """)
        env = {**os.environ, "ICLOUDDR_ELENCO_DIR": t}
        subprocess.run([sys.executable, "-c", prog], check=True, env=env)
        return json.load(gzip.open(os.path.join(t, "elenco-icloud-drive.json.gz"), "rt"))

    def test_errori_con_percorso(self):
        d = self.run_case(fail=True)
        # 0.3.1: la cartella che non si elenca e il file rotto restano «da verificare», il resto dell'elenco vale
        self.assertTrue(d["complete"])
        self.assertEqual(d["incomplete_paths"], ["/icloud/drive/Lavoro", "/icloud/drive/rotto"])
        self.assertEqual(d["n_errors"], 2)   # la cartella Lavoro e il file rotto
        self.assertEqual(d["ignore"], ["Home"])
        self.assertEqual(d["meta"]["/icloud/drive/a.txt"][0], 3)
        self.assertNotIn("/icloud/drive/Lavoro/b.txt", d["files"])

    def test_radice_illeggibile_incompleto(self):
        d = self.run_case(fail=False, root_fail=True)
        self.assertFalse(d["complete"])   # errore senza percorso: tutto l'elenco da verificare
        self.assertEqual(d["incomplete_paths"], [])

    def test_cartella_ok(self):
        d = self.run_case(fail=False)
        self.assertIn("/icloud/drive/Lavoro/b.txt", d["files"])
        self.assertEqual(d["n_errors"], 1)   # resta il file rotto


if __name__ == "__main__":
    unittest.main()
