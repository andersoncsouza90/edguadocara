"""INLABS: o DOU em XML. Os atos abaixo são FICTÍCIOS, no formato dos XML do INLABS."""

import io
import json
import os
import tempfile
import unittest
import zipfile
from datetime import date
from pathlib import Path
from unittest import mock

from radar import vigia
from radar.fontes import inlabs

XML = """<xml><article id="1" name="Portaria" pubName="DO1" artType="Portaria" pubDate="01/12/2026"
 artCategory="Ministério da Gestão e da Inovação em Serviços Públicos/Gabinete da Ministra"
 pdfPage="http://pesquisa.in.gov.br/imprensa/jsp/visualiza/index.jsp?data=01/12/2026&amp;jornal=515&amp;pagina=50">
<body><Identifica><![CDATA[PORTARIA MGI Nº 9.999, DE 30 DE NOVEMBRO DE 2026]]></Identifica><Ementa/>
<Texto><![CDATA[<p>Art. 1º Autorizar a realização de concurso público para o provimento de 100 cargos de
Auditor-Fiscal do Trabalho.</p>]]></Texto></body></article></xml>"""

XML_OUTRO = """<xml><article id="2" name="Aviso" pubName="DO3" artType="Aviso de Licitação" pubDate="01/12/2026"
 artCategory="Ministério da Saúde/Fundação Nacional de Saúde"><body><Identifica><![CDATA[AVISO DE LICITAÇÃO]]></Identifica>
<Texto><![CDATA[<p>Pregão eletrônico para aquisição de material.</p>]]></Texto></body></article></xml>"""


def zip_de(*xmls):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for i, x in enumerate(xmls):
            z.writestr(f"ato{i}.xml", x)
    return buf.getvalue()


class FakeCliente:
    def __init__(self, *a, **k):
        pass

    def zip_secao(self, dia, secao):
        return zip_de(XML, XML_OUTRO) if secao == "DO1" and dia == date(2026, 12, 1) else None


class TestLeitura(unittest.TestCase):
    def test_ler_zip(self):
        pubs = inlabs.ler_zip(zip_de(XML, XML_OUTRO), date(2026, 12, 1))
        self.assertEqual(len(pubs), 2)
        p = pubs[0]
        self.assertEqual(p.titulo, "PORTARIA MGI Nº 9.999, DE 30 DE NOVEMBRO DE 2026")
        self.assertEqual(p.data, "2026-12-01")
        self.assertIn("Auditor-Fiscal do Trabalho", p.texto)
        self.assertNotIn("<p>", p.texto)
        self.assertTrue(p.url.startswith("https://pesquisa.in.gov.br/"))
        self.assertEqual(p.tipo_ato, "Portaria")

    def test_sem_credenciais(self):
        with mock.patch.dict(os.environ, {"INLABS_EMAIL": "", "INLABS_SENHA": ""}):
            with self.assertRaises(inlabs.NaoConfigurado):
                inlabs.credenciais()


class TestVigiaDOU(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        base = Path(self.tmp.name)
        fontes = base / "fontes.json"
        fontes.write_text(json.dumps([{"id": "dou", "nome": "DOU", "veiculo": "DOU", "tipo": "dou", "secoes": ["do1"]}]))
        self.p = [mock.patch.object(vigia, "FONTES", fontes), mock.patch.object(vigia, "DIR", base / "vigia")]
        for p in self.p:
            p.start()

    def tearDown(self):
        for p in self.p:
            p.stop()
        self.tmp.cleanup()

    def test_via_inlabs(self):
        with mock.patch.dict(os.environ, {"INLABS_EMAIL": "x@exemplo.br", "INLABS_SENHA": "s"}), \
             mock.patch.object(inlabs, "Cliente", FakeCliente):
            novos, saude = vigia.vigiar(date(2026, 12, 1))
        self.assertTrue(saude["dou"]["ok"])
        self.assertEqual(saude["dou"]["via"], "INLABS")
        self.assertEqual(saude["dou"]["lidos"], 2)
        self.assertEqual([(n.orgao, n.tipo) for n in novos], [("MTE-AFT", "autorizacao")])

    def test_bloqueio_do_in_gov_br(self):
        bloqueio = "<html><body>Request Rejected The requested URL was rejected. Your support ID is: 1</body></html>"
        with mock.patch.dict(os.environ, {"INLABS_EMAIL": "", "INLABS_SENHA": ""}), \
             mock.patch.object(vigia, "http_get", lambda *a, **k: bloqueio):
            _, saude = vigia.vigiar(date(2026, 12, 1))
        self.assertFalse(saude["dou"]["ok"])
        self.assertIn("firewall", saude["dou"]["erro"])
        self.assertNotIn("layout", saude["dou"]["erro"])

    def test_sessao_sem_credencial_nao_apaga_leitura_do_inlabs(self):
        with mock.patch.dict(os.environ, {"INLABS_EMAIL": "x@exemplo.br", "INLABS_SENHA": "s"}), \
             mock.patch.object(inlabs, "Cliente", FakeCliente):
            vigia.vigiar(date(2026, 12, 1))                       # GitHub Actions, com secrets
        bloqueio = "<html>Request Rejected The requested URL was rejected.</html>"
        with mock.patch.dict(os.environ, {"INLABS_EMAIL": "", "INLABS_SENHA": ""}), \
             mock.patch.object(vigia, "http_get", lambda *a, **k: bloqueio):
            _, saude = vigia.vigiar(date(2026, 12, 1))            # sessão de curadoria, sem secrets
        self.assertTrue(saude["dou"]["ok"])
        self.assertEqual(saude["dou"]["via"], "INLABS")


if __name__ == "__main__":
    unittest.main()
