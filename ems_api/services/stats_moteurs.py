"""Moteurs liés aux affaires : reprise de leurs infos à la saisie et statistiques."""
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime
from typing import Optional

from sqlalchemy.orm import Session, joinedload

from ..models.affaire import Affaire, AffaireItem
from ..models.intervention import Intervention
from ..models.moteur import Moteur
from .numerotation import code_from_num_affaire

# Champ du chapitre -> champ du moteur du Parc
_CHAMPS_REPRIS = {"marque": "marque", "reference": "ref_constructeur"}


def _moteur_par_serie(db: Session, num_serie: Optional[str]) -> Optional[Moteur]:
    ns = (num_serie or "").strip()
    return db.query(Moteur).filter(Moteur.num_serie == ns).first() if ns else None


def reprendre_infos_moteur(db: Session, item: AffaireItem,
                           ancien_num_serie: Optional[str] = None) -> None:
    """Complète marque / référence d'un chapitre depuis le moteur du Parc qui
    porte son n° de série. Une valeur saisie à la main n'est jamais écrasée ;
    celles reprises d'un moteur précédent sont remplacées s'il change."""
    with db.no_autoflush:
        if ancien_num_serie and ancien_num_serie != item.num_serie:
            ancien = _moteur_par_serie(db, ancien_num_serie)
            for champ, source in _CHAMPS_REPRIS.items():
                if ancien and getattr(item, champ) == (getattr(ancien, source) or ""):
                    setattr(item, champ, "")
        moteur = _moteur_par_serie(db, item.num_serie)
        if not moteur:
            return
        for champ, source in _CHAMPS_REPRIS.items():
            if not (getattr(item, champ) or "").strip():
                setattr(item, champ, getattr(moteur, source) or "")


def _norm(val: Optional[str]) -> str:
    """Regroupe les variantes de saisie (« Leroy Somer » / « LEROY  SOMER »)."""
    return re.sub(r"\s+", " ", val or "").strip().upper()


def _iso(date_fr: Optional[str]) -> str:
    """JJ/MM/AAAA -> AAAA-MM-JJ (triable) ; "" si absente ou invalide."""
    try:
        return datetime.strptime((date_fr or "").strip(), "%d/%m/%Y").date().isoformat()
    except ValueError:
        return ""


def _montant(val) -> float:
    """« 37 296,50 € » -> 37296.5 ; 0 si vide ou illisible."""
    try:
        return float(re.sub(r"[\s€]", "", str(val or "")).replace(",", "."))
    except ValueError:
        return 0.0


def _noms_unifies(valeurs) -> dict:
    """Réunit « Stéphane X » / « Stephane  X » sous l'écriture la plus fréquente
    (à égalité, l'accentuée)."""
    variantes = defaultdict(Counter)
    for v in valeurs:
        if (v or "").strip():
            sans_accent = unicodedata.normalize("NFKD", v).encode("ascii", "ignore").decode()
            variantes[_norm(sans_accent)][v] += 1
    out = {}
    for c in variantes.values():
        choix = max(c, key=lambda v: (c[v], not v.isascii(), v))
        out.update({v: re.sub(r"\s+", " ", choix).strip() for v in c})
    return out


def _interventions_par_moteur(db: Session) -> dict:
    """Ids des bons par moteur, y compris comme moteur supplémentaire. Des ids et
    non un compte : un bon multi-moteurs ne doit compter qu'une fois au total."""
    par_moteur = defaultdict(list)
    for bon_id, moteur_id, supp in db.query(Intervention.id, Intervention.moteur_id,
                                    Intervention.moteurs_supplementaires_json):
        ids = {moteur_id} if moteur_id else set()
        try:
            ids.update(x["id"] for x in json.loads(supp or "[]") if x.get("id"))
        except (ValueError, TypeError, AttributeError):
            pass
        for i in ids:
            par_moteur[i].append(bon_id)
    return par_moteur


def moteurs_par_affaire(db: Session, tout_le_parc: bool = False) -> dict:
    """Même règle de rattachement que la liste des moteurs : le chapitre portant
    le n° de série fait foi, sinon code_affaire (code AAAANNNN ou référence
    interne). Un sous-ensemble sans lien propre suit son moteur principal.

    tout_le_parc : renvoie aussi les moteurs sans affaire (champs affaire vides).
    part_ht : montant HT de l'affaire divisé entre ses moteurs principaux, pour
    que la somme par marque, modèle… ne compte jamais une affaire deux fois."""
    affaires = db.query(Affaire).options(joinedload(Affaire.client)).all()
    par_id = {a.id: a for a in affaires}
    par_code = {}
    for a in affaires:
        if a.ref_interne:
            par_code.setdefault(a.ref_interne, a)
    for a in affaires:      # le code AAAANNNN prime sur une référence interne
        par_code[code_from_num_affaire(a.num_affaire)] = a

    par_serie = {}
    for ns, aff_id in (db.query(AffaireItem.num_serie, AffaireItem.affaire_id)
                         .filter(AffaireItem.num_serie != "")
                         .order_by(AffaireItem.updated_at.desc())):
        if aff_id in par_id:
            par_serie.setdefault(ns, par_id[aff_id])

    moteurs = db.query(Moteur).options(joinedload(Moteur.client)).order_by(Moteur.num_serie).all()
    moteurs_par_id = {m.id: m for m in moteurs}

    def _affaire_directe(m: Moteur) -> Optional[Affaire]:
        return par_serie.get(m.num_serie) or (
            par_code.get(m.code_affaire) if m.code_affaire else None)

    noms = {champ: _noms_unifies(getattr(a, champ) for a in affaires)
            for champ in ("charge_affaire", "resp_technique", "commercial", "fournisseur")}
    interventions = _interventions_par_moteur(db)

    retenus = []
    nb_principaux, nb_total = Counter(), Counter()
    for m in moteurs:
        parent = moteurs_par_id.get(m.parent_moteur_id) if m.parent_moteur_id else None
        a = _affaire_directe(m) or (_affaire_directe(parent) if parent else None)
        if a:
            nb_total[a.id] += 1
            nb_principaux[a.id] += parent is None
        if a or tout_le_parc:
            retenus.append((m, parent, a))
    avec_moteur = set(nb_total)

    lignes = []
    for m, parent, a in retenus:
        client = (a.client if a else None) or m.client
        code = code_from_num_affaire(a.num_affaire) if a else ""
        prix = _montant(a.prix_ht) if a else 0.0
        if a and parent and nb_principaux[a.id]:
            part = 0.0
        elif a:
            part = prix / (nb_principaux[a.id] or nb_total[a.id])
        else:
            part = 0.0
        lignes.append({
            "moteur_id":        m.id,
            "num_serie":        m.num_serie,
            "sous_ensemble":    parent is not None,
            "marque":           _norm(m.marque),
            "type_moteur":      _norm(m.type_moteur),
            "application":      _norm(m.application),
            "typologie":        _norm(m.typologie),
            "puissance":        (m.puissance_rpm or "").strip(),
            "navire":           _norm(m.navire or (a.navire_machine if a else "")),
            "client_nom":       client.nom if client else "",
            "interventions":    interventions.get(m.id, []),
            "nb_interventions": len(interventions.get(m.id, [])),
            "affaire_id":       a.id if a else None,
            "num_affaire":      a.num_affaire if a else "",
            "nom_projet":       (a.nom_projet or "") if a else "",
            "statut":           (a.statut or "") if a else "",
            "complexite":       (a.complexite or "") if a else "",
            "annee":            code[:4] if re.fullmatch(r"20\d{6}", code) else "",
            "date_debut":       _iso(a.date_debut) if a else "",
            "date_achat":       _iso(a.date_achat) if a else "",
            "date_livraison":   _iso(a.date_fin_prevue) if a else "",
            "prix_ht":          prix,
            "part_ht":          part,
            **{champ: noms[champ].get(getattr(a, champ), "") if a else "" for champ in noms},
        })
    sans = [{"affaire_id": a.id, "num_affaire": a.num_affaire,
             "nom_projet": a.nom_projet or "", "statut": a.statut or "",
             "client_nom": a.client.nom if a.client else ""}
            for a in sorted(affaires, key=lambda x: x.num_affaire or "", reverse=True)
            if a.id not in avec_moteur]
    return {"lignes": lignes, "nb_affaires": len(affaires), "affaires_sans_moteur": sans}
