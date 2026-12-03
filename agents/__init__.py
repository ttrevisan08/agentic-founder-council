"""Five executive agents and the shared Agno factory."""

from agents.ceo_strategy import ROLE as CEO_ROLE
from agents.ceo_strategy import build as build_ceo
from agents.cfo import ROLE as CFO_ROLE
from agents.cfo import build as build_cfo
from agents.cmo import ROLE as CMO_ROLE
from agents.cmo import build as build_cmo
from agents.coo import ROLE as COO_ROLE
from agents.coo import build as build_coo
from agents.cpo import ROLE as CPO_ROLE
from agents.cpo import build as build_cpo

__all__ = [
    "CEO_ROLE",
    "CFO_ROLE",
    "CMO_ROLE",
    "COO_ROLE",
    "CPO_ROLE",
    "build_ceo",
    "build_cfo",
    "build_cmo",
    "build_coo",
    "build_cpo",
]
