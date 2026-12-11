"""Prove della 0.4.5: FN dei contatti iCloud completato da N, altrimenti da ORG (pim/vcard.py, pim/vdir.py). Dati SINTETICI.
La parte con vdirsyncer vero gira solo dove c'è (nell'immagine: /opt/pim/venv/bin/python -m unittest discover -s tests)."""
import asyncio, os, shutil, subprocess, sys, tempfile, unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "pim"))
import vcard as V  # noqa: E402

try:
    import vdirsyncer  # noqa: F401
    VDIRSYNCER = True
except ImportError:
    VDIRSYNCER = False


def card(*righe, eol="\r\n"):
    return eol.join(["BEGIN:VCARD", "VERSION:3.0", "PRODID:-//Apple Inc.//iPhone OS 26.1//EN", *righe,
                     "UID:prova-0001", "END:VCARD", ""])


def leggi(p):
    with open(p, encoding="utf-8", newline="") as f:
        return f.read()


def srotola(t):
    return t.replace("\r\n ", "").replace("\n ", "")


class CompletaFN(unittest.TestCase):
    def test_fn_vuoto_da_n_anche_con_org(self):
        t = card("N:Rossi;Mario;Luigi;;", "FN:", "ORG:Scuola Esempio;", "TEL;type=CELL:+39 000 0000000")
        out = V.completa_fn(t)
        self.assertIn("\r\nFN:Mario Luigi Rossi\r\n", out)
        # il resto identico: stesse righe nello stesso ordine, cambia solo FN
        self.assertEqual([x for x in t.split("\r\n") if x != "FN:"],
                         [x for x in out.split("\r\n") if x != "FN:Mario Luigi Rossi"])

    def test_prefisso_e_suffisso_come_iphone(self):
        out = V.completa_fn(card("N:Bianchi;Anna;;Dott.ssa;Jr.", "FN:"))
        self.assertIn("\r\nFN:Dott.ssa Anna Bianchi Jr.\r\n", out)

    def test_n_vuoto_usa_org(self):
        out = V.completa_fn(card("N:;;;;", "FN:", "ORG:Scuola Esempio;Segreteria"))
        self.assertIn("\r\nFN:Scuola Esempio\r\n", out)

    def test_org_solo_reparto(self):
        self.assertIn("\r\nFN:Segreteria\r\n", V.completa_fn(card("N:;;;;", "FN:", "ORG:;Segreteria")))

    def test_fn_pieno_non_si_tocca(self):
        self.assertIsNone(V.completa_fn(card("N:Rossi;Mario;;;", "FN:Mario R.", "ORG:Scuola Esempio")))

    def test_niente_da_cui_prenderlo(self):
        self.assertIsNone(V.completa_fn(card("N:;;;;", "FN:", "EMAIL;type=INTERNET:prova@example.com")))

    def test_fn_mancante_si_aggiunge_dopo_n(self):
        out = V.completa_fn(card("N:Verdi;Carla;;;", "ORG:Ditta Prova"))
        righe = out.split("\r\n")
        self.assertEqual(righe[righe.index("N:Verdi;Carla;;;") + 1], "FN:Carla Verdi")

    def test_escape_e_virgole(self):
        out = V.completa_fn(card("N:D\\'Amico\\, De Santis;Gian,Paolo;;;", "FN:", "ORG:Prova\\, Esempio & C."))
        self.assertIn("\r\nFN:Gian Paolo D'Amico\\, De Santis\r\n", out)
        out = V.completa_fn(card("N:;;;;", "FN:", "ORG:Prova\\, Esempio & C.;"))
        self.assertIn("\r\nFN:Prova\\, Esempio & C.\r\n", out)

    def test_gruppo_e_parametri_tenuti(self):
        self.assertIn("\r\nitem1.FN;LANGUAGE=it:Mario Rossi\r\n",
                      V.completa_fn(card("N:Rossi;Mario;;;", "item1.FN;LANGUAGE=it:", "ORG:X")))

    def test_righe_lunghe_piegate_a_75_byte(self):
        nome = "Àèìòù" * 12
        out = V.completa_fn(card(f"N:Cognomeprovalunghissimo;{nome};;;", "FN:"))
        righe = out.split("\r\n")
        i = next(k for k, r in enumerate(righe) if r.startswith("FN:"))
        fn = [righe[i]] + [r for r in righe[i + 1:i + 4] if r.startswith(" ")]
        self.assertGreater(len(fn), 1)   # piegata davvero
        for r in fn:
            self.assertLessEqual(len(r.encode("utf-8")), 75)
        self.assertIn(f"\r\nFN:{nome} Cognomeprovalunghissimo\r\n", srotola(out))

    def test_n_piegato_e_a_capo_unix(self):
        t = card("N:Rossi;Ma", " rio;;;", "FN:", eol="\n")
        out = V.completa_fn(t)
        self.assertIn("\nFN:Mario Rossi\n", out)
        self.assertNotIn("\r", out)

    def test_quoted_printable_non_si_tocca(self):
        self.assertIsNone(V.completa_fn(card("N;ENCODING=QUOTED-PRINTABLE:Rossi;M=C3=A0rio;;;", "FN:")))

    def test_non_vcard(self):
        self.assertIsNone(V.completa_fn("BEGIN:VCALENDAR\r\nEND:VCALENDAR\r\n"))


class RiparaCartella(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.dir = os.path.join(self.t, "Contatti", "card")
        os.makedirs(self.dir)

    def tearDown(self):
        shutil.rmtree(self.t)

    def scrivi(self, nome, testo, mtime_ns=1_700_000_000_123_456_789):
        p = os.path.join(self.dir, nome)
        with open(p, "w", encoding="utf-8", newline="") as f:
            f.write(testo)
        os.utime(p, ns=(mtime_ns, mtime_ns))
        return p

    def test_sul_posto_stesso_inode_e_data(self):
        p = self.scrivi("a.vcf", card("N:Rossi;Mario;;;", "FN:", "ORG:Scuola Esempio"))
        q = self.scrivi("b.vcf", card("N:Rossi;Anna;;;", "FN:Anna Rossi"))
        prima, prima_q = os.stat(p), os.stat(q)
        self.assertEqual(V.ripara_cartella(os.path.join(self.t, "Contatti")), 1)
        dopo = os.stat(p)
        self.assertEqual((dopo.st_ino, dopo.st_mtime_ns), (prima.st_ino, prima.st_mtime_ns))
        self.assertIn("\r\nFN:Mario Rossi\r\n", leggi(p))
        self.assertEqual(os.stat(q).st_mtime_ns, prima_q.st_mtime_ns)
        self.assertEqual(V.ripara_cartella(os.path.join(self.t, "Contatti")), 0)   # già fatto: niente

    def test_hardlink_non_si_cambia(self):
        p = self.scrivi("a.vcf", card("N:Rossi;Mario;;;", "FN:"))
        os.link(p, os.path.join(self.t, "copia.vcf"))
        self.assertEqual(V.ripara_cartella(self.dir), 0)


@unittest.skipUnless(VDIRSYNCER, "vdirsyncer non installato (gira nell'immagine)")
class ConVdirsyncer(unittest.TestCase):
    """Server finto = cartella in sola lettura; copia locale come sul NAS. Avvio da vdir.py come fa accounts_sync."""

    def setUp(self):
        self.t = tempfile.mkdtemp()
        self.srv = os.path.join(self.t, "server", "card")
        self.loc = os.path.join(self.t, "Contatti")
        os.makedirs(self.srv)
        os.makedirs(os.path.join(self.t, "stato"))
        self.cfg = os.path.join(self.t, "config")
        with open(self.cfg, "w") as f:
            f.write(f"""[general]
status_path = "{self.t}/stato/"

[pair p]
a = "remote"
b = "local"
collections = ["from a"]
conflict_resolution = "a wins"

[storage remote]
type = "filesystem"
path = "{self.t}/server/"
fileext = ".vcf"
read_only = true

[storage local]
type = "filesystem"
path = "{self.loc}/"
fileext = ".vcf"
""")

    def tearDown(self):
        shutil.rmtree(self.t)

    def srv_card(self, uid, *righe):
        with open(os.path.join(self.srv, uid + ".vcf"), "w", encoding="utf-8", newline="") as f:
            f.write(card(*righe).replace("UID:prova-0001", "UID:" + uid))

    def vdir(self, *args):
        p = subprocess.run([sys.executable, os.path.join(ROOT, "pim", "vdir.py"), "-c", self.cfg, *args],
                           input="y\n" * 5, capture_output=True, text=True, env={**os.environ, "HOME": self.t})
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        return p.stdout + p.stderr

    def giro(self):
        self.vdir("discover")
        return self.vdir("sync")

    def loc_card(self, uid):
        return leggi(os.path.join(self.loc, "card", uid + ".vcf"))

    def test_nuovi_cambiati_e_stabili(self):
        self.srv_card("u1", "N:Rossi;Mario;;;", "FN:", "ORG:Scuola Esempio")
        self.srv_card("u2", "N:;;;;", "FN:", "ORG:Scuola Esempio")
        self.srv_card("u3", "N:Verdi;Carla;;;", "FN:Carla Verdi")
        out = self.giro()
        self.assertIn("Copying (uploading)", out)
        self.assertIn("\r\nFN:Mario Rossi\r\n", self.loc_card("u1"))
        self.assertIn("\r\nFN:Scuola Esempio\r\n", self.loc_card("u2"))
        self.assertIn("\r\nFN:Carla Verdi\r\n", self.loc_card("u3"))
        # giro successivo senza cambi sul server: nessuna copia, nessun conflitto
        out = self.giro()
        self.assertNotIn("Copying", out)
        self.assertNotIn("conflict", out.lower())
        # il contatto cambia sul server: aggiornato e di nuovo completo
        self.srv_card("u1", "N:Rossi;Mario;Luigi;;", "FN:", "ORG:Scuola Esempio")
        out = self.giro()
        self.assertIn("Copying (updating)", out)
        self.assertIn("\r\nFN:Mario Luigi Rossi\r\n", self.loc_card("u1"))
        self.assertNotIn("Copying", self.giro())

    def test_file_vecchi_riparati_senza_che_vdirsyncer_lo_veda(self):
        # copia fatta prima della 0.4.5 (vdirsyncer senza vdir.py): FN vuoto sul NAS
        self.srv_card("u1", "N:Rossi;Mario;;;", "FN:", "ORG:Scuola Esempio")
        subprocess.run([sys.executable, "-c", "import sys; from vdirsyncer.cli import app; sys.argv[0]='vdirsyncer'; sys.exit(app())",
                        "-c", self.cfg, "discover"], input="y\n" * 5, capture_output=True, text=True, env={**os.environ, "HOME": self.t}, check=True)
        subprocess.run([sys.executable, "-c", "import sys; from vdirsyncer.cli import app; sys.argv[0]='vdirsyncer'; sys.exit(app())",
                        "-c", self.cfg, "sync"], capture_output=True, text=True, env={**os.environ, "HOME": self.t}, check=True)
        self.assertIn("\r\nFN:\r\n", self.loc_card("u1"))
        self.assertEqual(V.ripara_cartella(self.loc), 1)
        self.assertIn("\r\nFN:Mario Rossi\r\n", self.loc_card("u1"))
        out = self.giro()
        self.assertNotIn("Copying", out)
        self.assertNotIn("conflict", out.lower())
        self.assertIn("\r\nFN:Mario Rossi\r\n", self.loc_card("u1"))

    def test_upload_diretto_etag_coerente(self):
        sys.path.insert(0, os.path.join(ROOT, "pim"))
        import vdir  # noqa: F401  (applica la modifica a FilesystemStorage)
        from vdirsyncer.storage.filesystem import FilesystemStorage
        from vdirsyncer.utils import get_etag_from_file
        from vdirsyncer.vobject import Item
        d = os.path.join(self.t, "diretto")
        os.makedirs(d)
        s = FilesystemStorage(path=d, fileext=".vcf")
        it = Item(card("N:Rossi;Mario;;;", "FN:"))
        href, etag = asyncio.run(s.upload(it))
        self.assertEqual(href, "prova-0001.vcf")
        self.assertEqual(etag, get_etag_from_file(os.path.join(d, href)))
        self.assertIn("\r\nFN:Mario Rossi\r\n", leggi(os.path.join(d, href)))
        ics = FilesystemStorage(path=d, fileext=".ics")   # i calendari non passano da vcard.py
        href, _ = asyncio.run(ics.upload(it))
        self.assertIn("\r\nFN:\r\n", leggi(os.path.join(d, href)))


if __name__ == "__main__":
    unittest.main()
