"""Endpoints REST du module Packaging : bons de livraison non chiffrés,
rattachés manuellement à une affaire."""
from datetime import datetime
from typing import List, Optional
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import Response
from sqlalchemy import or_
from sqlalchemy.orm import Session

from ..database import get_db
from ..models.affaire import Affaire, AffaireItem
from ..models.moteur import Moteur
from ..models.piece import Piece
from ..models.packaging import Packaging, PackagingLigne
from ..schemas.packaging import (
    PackagingCreate, PackagingUpdate, PackagingOut, ComposantSerialise,
)
from ..services.numerotation import next_num_packaging, code_from_num_affaire
from .affaires import _get_dossier, _create_arborescence

router = APIRouter(prefix="/packagings", tags=["packagings"])

STATUTS = ["Brouillon", "Prêt à expédier", "Expédié", "Livré", "Annulé"]


def _coerce(c, val):
    if val is not None:
        return val
    type_str = str(c.type)
    if type_str.startswith(("FLOAT", "INTEGER")):
        return 0
    if type_str.startswith(("DATETIME", "DATE")):
        return None
    return ""


def _to_out(p: Packaging) -> dict:
    d = {c.name: _coerce(c, getattr(p, c.name)) for c in p.__table__.columns}
    d["affaire_id"] = p.affaire_id
    lignes = []
    for l in p.lignes:
        ld = {c.name: _coerce(c, getattr(l, c.name)) for c in l.__table__.columns}
        ld["piece_id"] = l.piece_id
        lignes.append(ld)
    d["lignes"] = lignes
    d["nb_lignes"] = len(lignes)
    d["nb_series"] = sum(1 for l in p.lignes if (l.num_serie or "").strip())
    a = p.affaire
    d["affaire_num"] = a.num_affaire if a else None
    d["affaire_nom"] = a.nom_projet if a else None
    d["client_nom"] = a.client.nom if a and a.client else None
    return d


def _get(pid: str, db: Session) -> Packaging:
    p = db.query(Packaging).filter(Packaging.id == pid).first()
    if not p:
        raise HTTPException(404, "Packaging introuvable")
    return p


def _get_affaire(affaire_id: Optional[str], db: Session) -> Optional[Affaire]:
    if not affaire_id:
        return None
    a = db.query(Affaire).filter(Affaire.id == affaire_id).first()
    if not a:
        raise HTTPException(404, f"Affaire {affaire_id} introuvable")
    return a


def _join(*parts) -> str:
    return " ".join(p.strip() for p in parts if p and p.strip())


def composants_serialises(db: Session, affaire: Affaire) -> List[dict]:
    """Composants sérialisés affectés à l'affaire, sans doublon de n° de série.

    Sources, dans cet ordre :
    1. les chapitres de l'affaire qui portent un n° de série ;
    2. les moteurs du Parc liés à l'affaire (code_affaire = code AAAANNNN de
       l'affaire, ou n° de série référencé par un chapitre) ;
    3. les sous-ensembles (inverseur, réducteur…) de ces moteurs, juste après
       leur moteur principal.
    """
    out: List[dict] = []
    vus: set = set()

    def _add(reference, libelle, num_serie, origine):
        ns = (num_serie or "").strip()
        if not ns or ns.lower() in vus:
            return
        vus.add(ns.lower())
        out.append({"reference": (reference or "").strip(), "libelle": (libelle or "").strip(),
                    "num_serie": ns, "quantite": 1.0, "origine": origine})

    items = (db.query(AffaireItem)
               .filter(AffaireItem.affaire_id == affaire.id)
               .order_by(AffaireItem.ordre).all())
    items = [it for it in items if (it.num_serie or "").strip()]
    series_chapitres = [it.num_serie.strip() for it in items]

    filtres = []
    code = code_from_num_affaire(affaire.num_affaire) if affaire.num_affaire else ""
    if code:
        filtres.append(Moteur.code_affaire == code)
    if series_chapitres:
        filtres.append(Moteur.num_serie.in_(series_chapitres))
    moteurs = (db.query(Moteur).filter(or_(*filtres)).order_by(Moteur.num_serie).all()
               if filtres else [])
    par_serie = {m.num_serie.strip().lower(): m for m in moteurs if m.num_serie}

    def _libelle_moteur(m: Moteur) -> str:
        # La typologie d'un moteur principal est son secteur (PECHE, SERVITUDE…),
        # pas une désignation ; celle d'un sous-ensemble est son type (Inverseur…).
        nature = (m.typologie or "Sous-ensemble") if m.parent_moteur_id else "Moteur"
        return _join(nature, m.marque, m.type_moteur)

    def _add_moteur(m: Moteur):
        _add(m.ref_constructeur, _libelle_moteur(m), m.num_serie, "moteur")
        for se in m.sous_ensembles:
            _add(se.ref_constructeur, _libelle_moteur(se), se.num_serie, "moteur")

    for it in items:
        m = par_serie.get(it.num_serie.strip().lower())
        libelle = it.libelle or _join(it.type_item, it.marque)
        reference = it.reference or (m.ref_constructeur if m else "")
        _add(reference, libelle, it.num_serie, "chapitre")
        if m:
            _add_moteur(m)  # le moteur lui-même est déjà pris : ajoute ses sous-ensembles
    for m in moteurs:
        if m.parent_moteur_id and m.moteur_parent in moteurs:
            continue  # sera listé sous son moteur principal
        _add_moteur(m)
    return out


def _set_lignes(p: Packaging, lignes_in: list, db: Session) -> None:
    p.lignes.clear()
    db.flush()
    for i, l in enumerate(lignes_in):
        if not ((l.reference or "").strip() or (l.libelle or "").strip()
                or (l.num_serie or "").strip()):
            continue  # ligne vide
        piece_id = l.piece_id or None
        if piece_id and not db.query(Piece).filter(Piece.id == piece_id).first():
            piece_id = None
        p.lignes.append(PackagingLigne(
            id=str(uuid4()),
            piece_id=piece_id,
            reference=(l.reference or "").strip(),
            libelle=(l.libelle or "").strip(),
            num_serie=(l.num_serie or "").strip(),
            quantite=l.quantite if l.quantite is not None else 1,
            colis=(l.colis or "").strip(),
            origine=l.origine or "",
            ordre=i,
        ))


def _destinataire_depuis_affaire(p: Packaging, a: Affaire) -> None:
    """Pré-remplit le destinataire vide avec la livraison / le client de l'affaire."""
    if (p.destinataire_nom or p.destinataire_rue or p.destinataire_ville):
        return
    p.destinataire_nom = a.livraison_nom or (a.client.nom if a.client else "")
    p.destinataire_rue = a.livraison_rue or ""
    p.destinataire_code_postal = a.livraison_code_postal or ""
    p.destinataire_ville = a.livraison_ville or ""
    p.destinataire_pays = a.livraison_pays or "France"
    if not p.transporteur and a.transporteur:
        p.transporteur = a.transporteur
    if not p.num_suivi and a.num_suivi_transport:
        p.num_suivi = a.num_suivi_transport


@router.get("", response_model=List[PackagingOut])
def list_packagings(
    affaire_id: Optional[str] = Query(None),
    statut: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    db: Session = Depends(get_db),
):
    q = db.query(Packaging)
    if affaire_id:
        q = q.filter(Packaging.affaire_id == affaire_id)
    if statut:
        q = q.filter(Packaging.statut == statut)
    if search:
        like = f"%{search}%"
        q = q.outerjoin(Affaire, Affaire.id == Packaging.affaire_id).filter(or_(
            Packaging.num_bl.ilike(like),
            Packaging.destinataire_nom.ilike(like),
            Affaire.num_affaire.ilike(like),
            Affaire.nom_projet.ilike(like),
            Packaging.lignes.any(or_(PackagingLigne.reference.ilike(like),
                                     PackagingLigne.num_serie.ilike(like))),
        ))
    return [_to_out(p) for p in q.order_by(Packaging.created_at.desc()).all()]


@router.get("/statuts")
def get_statuts():
    return STATUTS


@router.get("/composants-affaire/{affaire_id}", response_model=List[ComposantSerialise],
            summary="Composants sérialisés affectés à une affaire (lignes de BL proposées)")
def get_composants_affaire(affaire_id: str, db: Session = Depends(get_db)):
    return composants_serialises(db, _get_affaire(affaire_id, db))


@router.get("/{pid}", response_model=PackagingOut)
def get_packaging(pid: str, db: Session = Depends(get_db)):
    return _to_out(_get(pid, db))


@router.post("", response_model=PackagingOut, status_code=201)
def create_packaging(body: PackagingCreate, db: Session = Depends(get_db)):
    a = _get_affaire(body.affaire_id, db)
    data = body.model_dump(exclude={"lignes", "auto_composants", "affaire_id"})
    p = Packaging(id=str(uuid4()), affaire_id=a.id if a else None,
                  num_bl=next_num_packaging(db), **data)
    db.add(p)
    db.flush()
    if a:
        _destinataire_depuis_affaire(p, a)
    lignes = body.lignes
    if not lignes and body.auto_composants and a:
        from ..schemas.packaging import PackagingLigneIn
        lignes = [PackagingLigneIn(**c) for c in composants_serialises(db, a)]
    _set_lignes(p, lignes, db)
    db.commit()
    db.refresh(p)
    return _to_out(p)


@router.put("/{pid}", response_model=PackagingOut)
def update_packaging(pid: str, body: PackagingUpdate, db: Session = Depends(get_db)):
    p = _get(pid, db)
    data = body.model_dump(exclude_unset=True)
    lignes = data.pop("lignes", None)
    if "affaire_id" in data:
        a = _get_affaire(data.pop("affaire_id"), db)
        p.affaire_id = a.id if a else None
    for field, val in data.items():
        if val is not None:
            setattr(p, field, val)
    if lignes is not None:
        _set_lignes(p, body.lignes, db)
    p.version = (p.version or 1) + 1
    db.commit()
    db.refresh(p)
    return _to_out(p)


@router.delete("/{pid}", status_code=204)
def delete_packaging(pid: str, db: Session = Depends(get_db)):
    db.delete(_get(pid, db))
    db.commit()


@router.get("/{pid}/pdf", response_class=Response,
            summary="Génère, archive (si lié à une affaire) et renvoie le bon de livraison en PDF")
def generer_pdf_packaging(pid: str, db: Session = Depends(get_db)):
    try:
        from weasyprint import HTML
    except ImportError as e:
        raise HTTPException(500, f"WeasyPrint non installé sur le serveur : {e}")
    try:
        from shared.affaire_pdf import build_bon_livraison_html
    except ImportError as e:
        raise HTTPException(500, f"shared.affaire_pdf indisponible : {e}")

    p = _get(pid, db)
    a = p.affaire
    a_dict = {c.name: getattr(a, c.name) for c in a.__table__.columns} if a else None
    if a_dict is not None:
        for champ in ("nom", "contact", "email", "telephone", "adresse"):
            a_dict[f"client_{champ}"] = (getattr(a.client, champ) or "") if a.client else ""
    p_dict = {c.name: getattr(p, c.name) for c in p.__table__.columns}
    lignes = [{c.name: getattr(l, c.name) for c in l.__table__.columns} for l in p.lignes]

    html_str = build_bon_livraison_html(p_dict, lignes, affaire=a_dict)
    try:
        pdf_bytes = HTML(string=html_str).write_pdf()
    except Exception as e:
        raise HTTPException(500, f"Échec génération PDF (WeasyPrint) : {e}")

    safe_num = p.num_bl.replace("/", "-").replace(" ", "_")
    if a:
        try:
            dossier = _get_dossier(a.id, db)
            _create_arborescence(dossier)
            dest = dossier / "TECHNIQUE" / "EXPEDITION" / f"{safe_num}.pdf"
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(pdf_bytes)
            p.pdf_path = str(dest)
        except Exception:
            pass  # l'archivage disque est un plus, ne doit pas bloquer le téléchargement

    p.date_generation = datetime.now()
    db.commit()
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{safe_num}.pdf"',
            "Cache-Control": "no-store",
        },
    )
