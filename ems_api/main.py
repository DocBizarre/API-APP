"""
═══════════════════════════════════════════════════════════════════════════════
  EMS – API  (serveur FastAPI)
═══════════════════════════════════════════════════════════════════════════════

Lancement :
    uvicorn ems_api.main:app --host 127.0.0.1 --port 8765 --reload

Documentation interactive auto-générée :
    http://127.0.0.1:8765/docs       (Swagger UI)
    http://127.0.0.1:8765/redoc      (ReDoc)

L'API expose des endpoints REST classiques :
    GET    /clients              liste
    GET    /clients/{id}         détail
    POST   /clients              création
    PUT    /clients/{id}         mise à jour
    DELETE /clients/{id}         suppression
    (idem pour /moteurs, /interventions, /garanties, /ameliorations, /techniciens)

═══════════════════════════════════════════════════════════════════════════════
"""
from contextlib import asynccontextmanager
from pathlib import Path
from fastapi import FastAPI, Depends, HTTPException, status, Header
from fastapi.middleware.cors import CORSMiddleware
from typing import Optional

import logging

from .config import settings
from ._logging import setup_logging
try:
    import sys, os; sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))
    from shared.version import __version__ as _APP_VERSION
except ImportError:
    _APP_VERSION = "1.8.0"
from .database import init_db

setup_logging()
logger = logging.getLogger(__name__)
from .routers import (
       clients, moteurs, techniciens,
       interventions, garanties, ameliorations, documents,
       types_intervention, types_moteur, statuts_garantie, stats_config, pieces, sync, admin,
       pdf_export, marques, affaires, contacts, updates, accuse_reception,
       bons_commande, intentions_achat, modeles_chapitre, fournisseurs, devis, navires,
       commerciaux, packagings,
   )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialisation au démarrage."""
    init_db()
    # Lancer la sauvegarde quotidienne en arrière-plan
    try:
        from .backup import planifier_quotidien
        planifier_quotidien()
    except Exception as e:
        logger.warning("Sauvegarde auto non démarrée : %s", e)
    yield


app = FastAPI(
    title="EMS API",
    description="API interne Emeraude Moteurs Systèmes — "
                "gestion des bons d'intervention, garanties, etc.",
    version=_APP_VERSION,
    lifespan=lifespan,
)

# Initialisation immédiate (en plus du lifespan, pour TestClient/import direct)
init_db()

# ─── CORS ────────────────────────────────────────────────────────────────────
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.CORS_ORIGINS,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["Content-Disposition"],
)


# ─── Authentification simple par clé d'API (optionnelle) ────────────────────
async def verify_api_key(x_api_key: Optional[str] = Header(None)):
    if not settings.AUTH_ENABLED:
        return  # pas d'auth
    if x_api_key != settings.API_KEY:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Clé d'API invalide ou manquante (header X-API-Key)")


# ─── Routes ──────────────────────────────────────────────────────────────────
@app.get("/")
def root():
    return {
        "service": "EMS API",
        "version": app.version,
        "docs": "/docs",
        "auth": "enabled" if settings.AUTH_ENABLED else "disabled",
    }


@app.get("/health")
def health():
    """Endpoint de santé (pour monitoring)."""
    return {"status": "ok"}


# ─── Enregistrement des routers ─────────────────────────────────────────────
deps = [Depends(verify_api_key)] if settings.AUTH_ENABLED else []
app.include_router(clients.router, dependencies=deps)
app.include_router(moteurs.router, dependencies=deps)
app.include_router(techniciens.router, dependencies=deps)
app.include_router(interventions.router, dependencies=deps)
app.include_router(garanties.router, dependencies=deps)
app.include_router(ameliorations.router, dependencies=deps)
app.include_router(documents.router, dependencies=deps)
app.include_router(types_intervention.router, dependencies=deps)
app.include_router(types_moteur.router, dependencies=deps)
app.include_router(statuts_garantie.router, dependencies=deps)
app.include_router(marques.router, dependencies=deps)
app.include_router(stats_config.router_stats, dependencies=deps)
app.include_router(stats_config.router_config, dependencies=deps)
app.include_router(pieces.router, dependencies=deps)
app.include_router(sync.router, dependencies=deps)
app.include_router(admin.router, dependencies=deps)
app.include_router(pdf_export.router, dependencies=deps)
app.include_router(pdf_export.router_render, dependencies=deps)
app.include_router(affaires.router, dependencies=deps)
app.include_router(bons_commande.router, dependencies=deps)
app.include_router(packagings.router, dependencies=deps)
app.include_router(intentions_achat.router, dependencies=deps)
app.include_router(devis.router, dependencies=deps)
app.include_router(contacts.router, dependencies=deps)
app.include_router(fournisseurs.router, dependencies=deps)
app.include_router(commerciaux.router, dependencies=deps)
app.include_router(navires.router, dependencies=deps)
app.include_router(accuse_reception.router, dependencies=deps)
app.include_router(modeles_chapitre.router, dependencies=deps)
# /updates sans authentification : tous les clients du réseau doivent y accéder
app.include_router(updates.router)

# /static : packages de mise à jour (zip) téléchargeables par les clients
_STATIC_DIR = Path(__file__).parent / "static"
_STATIC_DIR.mkdir(exist_ok=True)
from fastapi.staticfiles import StaticFiles
app.mount("/static", StaticFiles(directory=str(_STATIC_DIR)), name="static")

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("ems_api.main:app",
                host=settings.HOST, port=settings.PORT, reload=True)
