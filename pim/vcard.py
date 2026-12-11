"""0.4.5: FN dei contatti iCloud come lo mostra l'iPhone.

iCloud manda molti contatti con la riga «FN:» vuota e il nome solo in N (cognome;nome;secondo;prefisso;suffisso): l'iPhone
compone il nome da N, e se N è vuoto mostra l'azienda (ORG). vdirsyncer copia il vCard com'è, quindi i programmi che leggono
FN (il Raccoglitore di famiglia fino alla 0.2.77) vedevano solo l'azienda: tutti i compagni di una scuola in una scheda.
Qui FN vuoto o mancante diventa «Prefisso Nome Secondo Cognome Suffisso» da N, altrimenti ORG. Il resto del vCard non cambia
(stesse righe, stesso ordine, stessi a capo); un FN già pieno non si tocca.

- completa_fn(testo) → testo con FN completato, o None se non c'è niente da cambiare.
- ripara_cartella(dest) → completa i .vcf già scritti, sul posto, tenendo inode e data di modifica: l'etag di vdirsyncer
  (mtime;inode) resta lo stesso e il giro dopo non li vede cambiati (il server è in sola lettura).
- vdir.py avvia vdirsyncer con upload/update dello storage locale che passano da completa_fn: i contatti nuovi o cambiati
  arrivano sul NAS già completi.
"""
import os
import re

_NOME = re.compile(r"^(?:[A-Za-z0-9-]+\.)?([A-Za-z0-9-]+)([;:])")


def _prop(linea):
    """(nome in maiuscolo, parametri, valore) di una riga logica (già srotolata)."""
    m = _NOME.match(linea)
    if not m:
        return None, "", ""
    nome = m.group(1).upper()
    resto = linea[m.end(1):]
    # i parametri possono contenere «:» solo fra virgolette
    i, q = 0, False
    while i < len(resto):
        c = resto[i]
        if c == '"':
            q = not q
        elif c == ":" and not q:
            break
        i += 1
    return nome, resto[:i], resto[i + 1:]


def _campi(valore):
    """Campi di un valore strutturato (N, ORG): divisi sui «;» non preceduti da «\\», poi senza escape."""
    out, cur, i = [], [], 0
    while i < len(valore):
        c = valore[i]
        if c == "\\" and i + 1 < len(valore):
            n = valore[i + 1]
            cur.append("\n" if n in "nN" else n)
            i += 2
            continue
        if c == ";":
            out.append("".join(cur))
            cur = []
        elif c == ",":   # più valori nello stesso campo (es. due secondi nomi): separati da spazio
            cur.append(" ")
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return [" ".join(x.split()) for x in out]


def _escape(t):
    return t.replace("\\", "\\\\").replace("\n", "\\n").replace(",", "\\,").replace(";", "\\;")


def nome_da_mostrare(n, org):
    """Il nome come lo mostra l'iPhone: da N (valore grezzo, o None) e, se N non dà nulla, da ORG."""
    if n is not None:
        c = (_campi(n) + [""] * 5)[:5]
        cognome, nome, secondo, prefisso, suffisso = c
        t = " ".join(x for x in (prefisso, nome, secondo, cognome, suffisso) if x)
        if t:
            return t
    if org is not None:
        for x in _campi(org):
            if x:
                return x
    return ""


def _piega(linea, eol):
    """Righe di al massimo 75 byte (RFC 6350 3.2), senza spezzare un carattere UTF-8."""
    b = linea.encode("utf-8")
    if len(b) <= 75:
        return linea
    parti, cur, lim = [], b"", 75
    for ch in linea:
        e = ch.encode("utf-8")
        if len(cur) + len(e) > lim:
            parti.append(cur.decode("utf-8"))
            cur, lim = b"", 74   # le righe di continuazione cominciano con uno spazio
        cur += e
    parti.append(cur.decode("utf-8"))
    return (eol + " ").join(parti)


def completa_fn(testo):
    if "BEGIN:VCARD" not in testo.upper():
        return None
    eol = "\r\n" if "\r\n" in testo else "\n"
    fisiche = testo.split(eol)
    # righe logiche: (prima riga fisica, ultima+1, testo srotolato)
    logiche, i = [], 0
    while i < len(fisiche):
        j = i + 1
        while j < len(fisiche) and fisiche[j][:1] in (" ", "\t"):
            j += 1
        logiche.append((i, j, fisiche[i] + "".join(x[1:] for x in fisiche[i + 1:j])))
        i = j
    cambi = []   # (inizio, fine, righe nuove): fine == inizio per un inserimento
    prof, card = 0, None
    for a, b, l in logiche:
        nome, par, val = _prop(l)
        if nome == "BEGIN":
            prof += 1
            if prof == 1 and val.strip().upper() == "VCARD":
                card = {"fn": None, "n": None, "org": None, "dopo_n": None, "dopo_ver": None, "dopo_begin": b, "enc": False}
            continue
        if nome == "END":
            if prof == 1 and card is not None:
                fn = card["fn"]
                if (fn is None or not fn[2].strip()) and not card["enc"]:
                    t = nome_da_mostrare(card["n"], card["org"])
                    if t:
                        if fn is not None:
                            cambi.append((fn[0], fn[1], [_piega(fn[3] + _escape(t), eol)]))
                        else:
                            pos = card["dopo_n"] or card["dopo_ver"] or card["dopo_begin"]
                            cambi.append((pos, pos, [_piega("FN:" + _escape(t), eol)]))
                card = None
            prof -= 1
            continue
        if prof != 1 or card is None:
            continue
        if nome in ("N", "ORG", "FN") and re.search(r"(?i)ENCODING=", par):
            card["enc"] = True   # vCard 2.1 quoted-printable: meglio non toccarlo
        if nome == "FN" and card["fn"] is None:
            prefisso = l[:len(l) - len(val)]   # «FN:» o «FN;LANGUAGE=it:» o «item1.FN:»
            card["fn"] = (a, b, val, prefisso)
        elif nome == "N" and card["n"] is None:
            card["n"], card["dopo_n"] = val, b
        elif nome == "ORG" and card["org"] is None:
            card["org"] = val
        elif nome == "VERSION":
            card["dopo_ver"] = b
    if not cambi:
        return None
    for a, b, nuove in sorted(cambi, reverse=True):
        fisiche[a:b] = nuove
    return eol.join(fisiche)


def ripara_file(path):
    """Completa FN in un .vcf già sul NAS. Sul posto (stesso inode) e con la stessa data di modifica, così l'etag di
    vdirsyncer non cambia. Torna True se il file è stato riscritto."""
    st = os.stat(path)
    if st.st_nlink > 1:   # un altro nome per lo stesso file (istantanea a hardlink): non lo si cambia di nascosto
        return False
    with open(path, "rb") as f:
        dati = f.read()
    try:
        testo = dati.decode("utf-8")
    except UnicodeDecodeError:
        return False
    nuovo = completa_fn(testo)
    if nuovo is None:
        return False
    with open(path, "r+b") as f:
        f.write(nuovo.encode("utf-8"))
        f.truncate()
        f.flush()
        os.fsync(f.fileno())
    os.utime(path, ns=(st.st_atime_ns, st.st_mtime_ns))
    return True


def ripara_cartella(dest, ext=".vcf"):
    """Tutti i .vcf di una copia dei contatti. Torna quanti sono stati completati; un file illeggibile si salta."""
    n = 0
    for root, _dirs, files in os.walk(dest):
        for f in files:
            if f.endswith(ext):
                try:
                    n += ripara_file(os.path.join(root, f))
                except OSError:
                    pass
    return n
