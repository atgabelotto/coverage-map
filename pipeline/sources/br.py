from . import RAW, Grid, read_kml

META = {
    "cc": "BR", "name": "Brazil", "bounds": [[-74, -34], [-34.7, 5.3]],
    "source": "Anatel Dados Abertos, areas cobertas (Oct 2026), CC BY",
    "url": "https://www.anatel.gov.br/dadosabertos/paineis_de_dados/infraestrutura/", "date": "2026-10-10",
    "tech_note": "4G and 5G predicted coverage by state, simplified by Anatel",
    "official": {"vivo": "https://www.vivo.com.br/para-voce/produtos-e-servicos/para-celular/cobertura",
                 "claro": "https://www.claro.com.br/mapa-de-cobertura",
                 "tim": "https://www.tim.com.br/para-voce/cobertura"},
}
BBOX = (-74.1, -33.8, -34.7, 5.3)
OPS = {"CLARO": "claro", "TIM": "tim", "VIVO": "vivo"}


def build():
    """Needs data/raw/br/kml/{4G,5G}_{CLARO,TIM,VIVO}_<uf>_municipio_simple.kml from areas_cobertas.zip."""
    grid = Grid(BBOX)
    cov = {}
    for code, op in OPS.items():
        for tech in ("4G", "5G"):
            geoms = [g for f in sorted((RAW / "br/kml").glob(f"{tech}_{code}_*_municipio_simple.kml"))
                     for g in read_kml(f)]
            cov.setdefault(op, {})[tech] = grid.covered(geoms)
    return cov
