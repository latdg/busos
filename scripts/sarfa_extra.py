"""Línies de la Sarfa (Moventis) que no surten al GTFS de la Generalitat — La TdG · 21.12.2026

La línia 55 (Girona - Monells - la Bisbal) només és al GTFS propi de la Sarfa, que
es publica al Punt d'Accés Nacional de transport (NAP) del Ministeri. Aquest script
s'executa després de gtfs_baix.py: baixa aquell GTFS, en treu NOMÉS les línies de
LINIES, les processa amb el mateix codi que la resta i les afegeix a data/busos.json
i data/trams.json, perquè el mapa les mostri igual que les altres (busos en moviment,
parades, properes sortides).

Fonts, per ordre:
  1. NAP, amb la clau del secret NAP_API_KEY (capçalera «ApiKey»).
  2. Còpia diària de la Mobility Database (feed mdb-2764).
  3. L'última còpia bona del zip (memòria cau d'Actions).
  4. Si tot falla, es tornen a posar les dades de l'última vegada (data/sarfa.json).
Si una línia de LINIES apareix algun dia al GTFS de la Generalitat, no s'afegeix
(per no tenir-la repetida).
"""
import json, os, sys, time, urllib.request
from datetime import datetime

sys.path.insert(0, os.path.dirname(__file__))
import gtfs_baix as G  # noqa: E402

ARREL = os.path.join(os.path.dirname(__file__), "..")
BUSOS = os.path.join(ARREL, "data", "busos.json")
TRAMS = os.path.join(ARREL, "data", "trams.json")
DESAT = os.path.join(ARREL, "data", "sarfa.json")              # última extracció bona (per si falla)
MEMORIA_TRAMS = os.path.join(ARREL, "data", "trams_sarfa.json")  # trams de la Sarfa, amb els codis originals
REGISTRE = os.path.join(ARREL, "data", "sarfa-registre.txt")
COPIA = os.path.join(ARREL, ".gtfs", "sarfa.zip")

LINIES = {"55"}                       # números de línia que s'agafen del GTFS de la Sarfa
FICHERO_NAP = 1576                    # «Sarfa autobuses» al NAP
NAP = "https://nap.transportes.gob.es/api/Fichero"
MOBILITY = "https://files.mobilitydatabase.org/mdb-2764/latest.zip"
PREFIX = "S-"                         # codis propis, perquè no es barregin amb els de la Generalitat

registre = []


def log(*a):
    t = " ".join(str(x) for x in a)
    print(t)
    registre.append(t)


def get(url, capsal=None, timeout=120):
    req = urllib.request.Request(url, headers={"User-Agent": "latdg-busos/1.0", **(capsal or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def baixa():
    clau = os.environ.get("NAP_API_KEY", "").strip()
    intents = []
    if clau:
        def nap_link():
            url = get(f"{NAP}/downloadLink/{FICHERO_NAP}", {"ApiKey": clau}, 60).decode("utf-8", "replace").strip().strip('"')
            if not url.startswith("http"):
                raise ValueError("resposta inesperada: " + url[:80])
            return get(url)
        intents.append(("NAP (enllaç signat)", nap_link))
        intents.append(("NAP (baixada directa)", lambda: get(f"{NAP}/download/{FICHERO_NAP}", {"ApiKey": clau})))
    else:
        log("⚠️ No hi ha el secret NAP_API_KEY: provo la còpia de la Mobility Database.")
    intents.append(("Mobility Database", lambda: get(MOBILITY)))
    for ronda in range(2):
        if ronda:
            time.sleep(20)
        for nom, f in intents:
            try:
                data = f()
                if data[:2] == b"PK":
                    log(f"✅ GTFS de la Sarfa baixat de: {nom} ({len(data) // 1024} kB)")
                    os.makedirs(os.path.dirname(COPIA), exist_ok=True)
                    with open(COPIA, "wb") as fz:
                        fz.write(data)
                    return data
                log(f"⚠️ {nom}: no és un zip")
            except Exception as e:  # noqa: BLE001
                log(f"⚠️ {nom}: {e}")
    if os.path.isfile(COPIA) and os.path.getsize(COPIA) > 0:
        log("⚠️ Faig servir l'última còpia bona del GTFS de la Sarfa.")
        with open(COPIA, "rb") as fz:
            return fz.read()
    return None


def extreu(data):
    """Processa el GTFS de la Sarfa amb el codi de sempre i en deixa només les línies de LINIES."""
    G.TRAMS = MEMORIA_TRAMS        # la memòria de trams de la Sarfa, a part
    res = G.processa(data)
    trams = res.pop("_trams", {})
    rutes = {rid: r for rid, r in res["rutes"].items() if r["c"] in LINIES}
    if not rutes:
        raise ValueError("el GTFS de la Sarfa no porta cap de les línies " + ", ".join(sorted(LINIES)))
    dies = {d: [v for v in vs if v["r"] in rutes] for d, vs in res["dies"].items()}
    usades = {sid for vs in dies.values() for v in vs for sid, _ in v["s"]}
    usats = {f"{a}>{b}" for vs in dies.values() for v in vs for (a, _), (b, _) in zip(v["s"], v["s"][1:])}
    with open(MEMORIA_TRAMS, "w", encoding="utf-8") as f:
        json.dump({"font": "shapes.txt del GTFS de la Sarfa o OSRM", "trams": dict(sorted(trams.items()))},
                  f, ensure_ascii=False, separators=(",", ":"))
    p = lambda x: PREFIX + x  # noqa: E731
    return {
        "generat": res["generat"],
        "parades": {p(s): res["parades"][s] for s in sorted(usades) if s in res["parades"]},
        "rutes": {p(rid): r for rid, r in rutes.items()},
        "dies": {d: [{**v, "r": p(v["r"]), "s": [[p(s), m] for s, m in v["s"]]} for v in vs] for d, vs in dies.items()},
        "trams": {f"{p(a)}>{p(b)}": t for k, t in trams.items() if k in usats for a, b in [k.split(">", 1)]},
    }


def afegeix(sarfa):
    with open(BUSOS, encoding="utf-8") as f:
        b = json.load(f)
    gen = {r["c"] for r in b["rutes"].values()}
    try:
        with open(os.path.join(ARREL, "scripts", "horaris_fonts.json"), encoding="utf-8") as f:
            nums = {v.get("num") for k, v in json.load(f).items() if not k.startswith("_") and k in gen}
    except Exception:  # noqa: BLE001
        nums = set()
    repetides = {rid for rid, r in sarfa["rutes"].items() if r["c"] in gen or r["c"] in nums}
    for rid in repetides:
        log(f"ℹ️ La línia {sarfa['rutes'][rid]['c']} ja surt al GTFS de la Generalitat: no s'afegeix.")
    rutes = {k: v for k, v in sarfa["rutes"].items() if k not in repetides}
    if not rutes:
        return 0
    b["rutes"].update(rutes)
    b["parades"].update(sarfa["parades"])
    afegits = 0
    for d, vs in sarfa["dies"].items():
        if d not in b["dies"]:
            continue        # només els dies que el mapa ja mostra
        nous = [v for v in vs if v["r"] in rutes]
        b["dies"][d] = sorted(b["dies"][d] + nous, key=lambda v: v["s"][0][1])
        afegits += len(nous)
    if "Sarfa" not in b.get("font", ""):
        b["font"] = b.get("font", "") + " · Sarfa, línia " + ", ".join(sorted(r["c"] for r in rutes.values())) + " (GTFS del NAP)"
    with open(BUSOS, "w", encoding="utf-8") as f:
        json.dump(b, f, ensure_ascii=False, separators=(",", ":"))
    with open(TRAMS, encoding="utf-8") as f:
        t = json.load(f)
    t["trams"].update(sarfa["trams"])
    t["trams"] = dict(sorted(t["trams"].items()))
    with open(TRAMS, "w", encoding="utf-8") as f:
        json.dump(t, f, ensure_ascii=False, separators=(",", ":"))
    return afegits


def main():
    log("Sarfa · " + datetime.now(G.TZ).strftime("%d.%m.%Y %H.%M"))
    sarfa = None
    data = baixa()
    if data:
        try:
            sarfa = extreu(data)
            with open(DESAT, "w", encoding="utf-8") as f:
                json.dump(sarfa, f, ensure_ascii=False, separators=(",", ":"))
        except Exception as e:  # noqa: BLE001
            log(f"⚠️ No s'ha pogut processar el GTFS de la Sarfa: {e}")
    if sarfa is None and os.path.isfile(DESAT):
        log("⚠️ Torno a posar les dades de la Sarfa de l'última vegada.")
        with open(DESAT, encoding="utf-8") as f:
            sarfa = json.load(f)
    if sarfa is None:
        log("❌ Sense dades de la Sarfa: el mapa queda només amb les línies de la Generalitat.")
    else:
        n = afegeix(sarfa)
        per_dia = {d: len(vs) for d, vs in sarfa["dies"].items()}
        log(f"✅ Línies afegides: {', '.join(sorted(r['c'] for r in sarfa['rutes'].values()))} · "
            f"{len(sarfa['parades'])} parades · {n} viatges en total · viatges per dia {per_dia}")
    with open(REGISTRE, "w", encoding="utf-8") as f:
        f.write("\n".join(registre) + "\n")


if __name__ == "__main__":
    main()
