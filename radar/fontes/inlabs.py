"""INLABS (Imprensa Nacional): o DOU em XML, canal oficial para acesso automatizado.

Desde 26/11/2026 o www.in.gov.br recusa acessos vindos de servidores em nuvem
(GitHub Actions, sessões do Claude) com a página "Request Rejected" do
firewall. O INLABS é o serviço de dados abertos da própria Imprensa Nacional:
exige cadastro gratuito em https://inlabs.in.gov.br e entrega cada seção do
dia como um ZIP de arquivos XML, já com o texto integral de cada ato.

Credenciais: variáveis de ambiente INLABS_EMAIL e INLABS_SENHA (no GitHub,
secrets do repositório). Nunca grave a senha em arquivo do projeto.
"""

from __future__ import annotations

import html
import http.cookiejar
import io
import os
import re
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import xml.etree.ElementTree as ET
from datetime import date

from ..modelos import Publicacao
from . import USER_AGENT

BASE = "https://inlabs.in.gov.br"
COOKIE_SESSAO = "inlabs_session_cookie"


class NaoConfigurado(RuntimeError):
    """Sem INLABS_EMAIL/INLABS_SENHA nesta máquina."""


class ErroLogin(RuntimeError):
    pass


def credenciais() -> tuple[str, str]:
    email, senha = os.environ.get("INLABS_EMAIL", "").strip(), os.environ.get("INLABS_SENHA", "")
    if not email or not senha:
        raise NaoConfigurado("INLABS_EMAIL/INLABS_SENHA não definidos")
    return email, senha


class Cliente:
    def __init__(self, email: str, senha: str, timeout: int = 60):
        self.timeout = timeout
        self.jar = http.cookiejar.CookieJar()
        self.op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.jar))
        self.op.addheaders = [("User-Agent", USER_AGENT)]
        self._login(email, senha)

    def _login(self, email: str, senha: str) -> None:
        dados = urllib.parse.urlencode({"email": email, "password": senha}).encode()
        self.op.open(f"{BASE}/logar.php", dados, timeout=self.timeout).read()
        if not any(c.name == COOKIE_SESSAO for c in self.jar):
            raise ErroLogin("login no INLABS recusado (confira e-mail e senha do cadastro)")

    def zip_secao(self, dia: date, secao: str) -> bytes | None:
        """ZIP da seção (DO1, DO2, DO3, DO1E...) do dia; None se não houver edição."""
        nome = f"{dia.isoformat()}-{secao}.zip"
        url = f"{BASE}/index.php?" + urllib.parse.urlencode({"p": dia.isoformat(), "dl": nome})
        req = urllib.request.Request(url, headers={"origem": "736372697074"})
        try:
            with self.op.open(req, timeout=self.timeout) as r:
                corpo = r.read()
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            raise
        if not corpo.startswith(b"PK"):          # página HTML no lugar do ZIP: sem edição ou sessão caiu
            if b"logar.php" in corpo[:5000]:
                raise ErroLogin("sessão do INLABS expirou")
            return None
        return corpo


def _texto(trecho: str | None) -> str:
    t = re.sub(r"<br\s*/?>|</p>", "\n", trecho or "", flags=re.I)
    return re.sub(r"[ \t]+", " ", html.unescape(re.sub(r"<[^>]+>", " ", t))).strip()


def _iso(data_br: str, padrao: date) -> str:
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", data_br or "")
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else padrao.isoformat()


def ler_zip(conteudo: bytes, dia: date) -> list[Publicacao]:
    pubs = []
    with zipfile.ZipFile(io.BytesIO(conteudo)) as z:
        for nome in z.namelist():
            if not nome.lower().endswith(".xml"):
                continue
            try:
                raiz = ET.fromstring(z.read(nome))
            except ET.ParseError:
                continue
            for art in raiz.iter("article"):
                corpo = art.find("body")
                campo = (lambda tag: (corpo.findtext(tag) if corpo is not None else "") or "")
                titulo = _texto(campo("Identifica")) or _texto(campo("Titulo")) or art.get("name", "")
                url = art.get("pdfPage") or f"{BASE}/index.php?p={dia.isoformat()}"
                pubs.append(Publicacao(
                    fonte="DOU",
                    data=_iso(art.get("pubDate", ""), dia),
                    titulo=titulo,
                    texto=_texto(" ".join(filter(None, [campo("Ementa"), campo("Texto")]))),
                    url=url.replace("http://", "https://", 1),
                    hierarquia=art.get("artCategory", ""),
                ))
                pubs[-1].tipo_ato = art.get("artType", "")  # usado no filtro do vigia
    return pubs


def coletar(dia: date, secoes=("DO1", "DO3", "DO1E", "DO3E"), cliente: Cliente | None = None) -> list[Publicacao]:
    cliente = cliente or Cliente(*credenciais())
    pubs = []
    for secao in secoes:
        conteudo = cliente.zip_secao(dia, secao)
        if conteudo:
            pubs += ler_zip(conteudo, dia)
    return pubs
