"""Schemas Pydantic - Packaging (bon de livraison non chiffré) & PackagingLigne."""
from __future__ import annotations
from datetime import datetime
from typing import Optional, List
from pydantic import BaseModel


class PackagingLigneIn(BaseModel):
    piece_id:  Optional[str] = None
    reference: str = ""
    libelle:   str = ""
    num_serie: str = ""
    quantite:  float = 1.0
    colis:     str = ""
    origine:   str = ""
    ordre:     int = 0


class PackagingLigneOut(BaseModel):
    id:           str
    packaging_id: str
    piece_id:     Optional[str] = None
    reference:    str = ""
    libelle:      str = ""
    num_serie:    str = ""
    quantite:     float = 1.0
    colis:        str = ""
    origine:      str = ""
    ordre:        int = 0

    model_config = {"from_attributes": True}


class _PackagingBase(BaseModel):
    destinataire_nom:         str = ""
    destinataire_rue:         str = ""
    destinataire_code_postal: str = ""
    destinataire_ville:       str = ""
    destinataire_pays:        str = "France"
    destinataire_contact:     str = ""
    destinataire_tel:         str = ""
    destinataire_email:       str = ""
    expediteur_nom:           str = ""
    expediteur_email:         str = ""
    expediteur_tel:           str = ""
    date_expedition:          str = ""
    date_livraison_prevue:    str = ""
    transporteur:             str = ""
    num_suivi:                str = ""
    nb_colis:                 int = 0
    poids_total:              str = ""
    dimensions:               str = ""
    observations:             str = ""
    notes:                    str = ""
    statut:                   str = "Brouillon"


class PackagingCreate(_PackagingBase):
    affaire_id: Optional[str] = None
    lignes:     List[PackagingLigneIn] = []
    # True : reprend les composants sérialisés de l'affaire quand aucune ligne
    # n'est fournie (création rapide depuis la fiche affaire).
    auto_composants: bool = False


class PackagingUpdate(BaseModel):
    affaire_id:               Optional[str] = None
    destinataire_nom:         Optional[str] = None
    destinataire_rue:         Optional[str] = None
    destinataire_code_postal: Optional[str] = None
    destinataire_ville:       Optional[str] = None
    destinataire_pays:        Optional[str] = None
    destinataire_contact:     Optional[str] = None
    destinataire_tel:         Optional[str] = None
    destinataire_email:       Optional[str] = None
    expediteur_nom:           Optional[str] = None
    expediteur_email:         Optional[str] = None
    expediteur_tel:           Optional[str] = None
    date_expedition:          Optional[str] = None
    date_livraison_prevue:    Optional[str] = None
    transporteur:             Optional[str] = None
    num_suivi:                Optional[str] = None
    nb_colis:                 Optional[int] = None
    poids_total:              Optional[str] = None
    dimensions:               Optional[str] = None
    observations:             Optional[str] = None
    notes:                    Optional[str] = None
    statut:                   Optional[str] = None
    lignes:                   Optional[List[PackagingLigneIn]] = None


class PackagingOut(_PackagingBase):
    id:              str
    affaire_id:      Optional[str] = None
    affaire_num:     Optional[str] = None
    affaire_nom:     Optional[str] = None
    client_nom:      Optional[str] = None
    num_bl:          str
    date_generation: Optional[datetime] = None
    pdf_path:        str = ""
    version:         int = 1
    lignes:          List[PackagingLigneOut] = []
    nb_lignes:       int = 0
    nb_series:       int = 0   # lignes portant un n° de série
    created_at:      Optional[datetime] = None
    updated_at:      Optional[datetime] = None

    model_config = {"from_attributes": True}


class ComposantSerialise(BaseModel):
    """Composant sérialisé affecté à une affaire, proposé comme ligne de BL."""
    reference: str = ""
    libelle:   str = ""
    num_serie: str
    quantite:  float = 1.0
    origine:   str = ""   # "chapitre" ou "moteur"
