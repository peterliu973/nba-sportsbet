"""Team code mapping between the Kaggle odds dataset and NBA tricodes."""

# Canonical NBA tricodes, as used by nba_api (TEAM_ABBREVIATION).
NBA_TEAMS = frozenset({
    "ATL", "BKN", "BOS", "CHA", "CHI", "CLE", "DAL", "DEN", "DET", "GSW",
    "HOU", "IND", "LAC", "LAL", "MEM", "MIA", "MIL", "MIN", "NOP", "NYK",
    "OKC", "ORL", "PHI", "PHX", "POR", "SAC", "SAS", "TOR", "UTA", "WAS",
})

# The Kaggle dataset uses lowercase ESPN-style codes. Only current franchises
# are listed; older codes (e.g. "nj", "sea") will raise until they are needed.
KAGGLE_TO_NBA = {
    "atl": "ATL", "bkn": "BKN", "bos": "BOS", "cha": "CHA", "chi": "CHI",
    "cle": "CLE", "dal": "DAL", "den": "DEN", "det": "DET", "gs": "GSW",
    "hou": "HOU", "ind": "IND", "lac": "LAC", "lal": "LAL", "mem": "MEM",
    "mia": "MIA", "mil": "MIL", "min": "MIN", "no": "NOP", "ny": "NYK",
    "okc": "OKC", "orl": "ORL", "phi": "PHI", "phx": "PHX", "por": "POR",
    "sa": "SAS", "sac": "SAC", "tor": "TOR", "utah": "UTA", "wsh": "WAS",
}


def to_nba(code: str) -> str:
    """Map a Kaggle team code to an NBA tricode. Raises on unknown codes so a
    bad mapping fails loudly instead of silently dropping games."""
    try:
        return KAGGLE_TO_NBA[code.strip().lower()]
    except KeyError:
        raise ValueError(f"Unknown Kaggle team code: {code!r}") from None
