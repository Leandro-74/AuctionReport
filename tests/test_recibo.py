import copy
import tempfile
import unittest
from datetime import date
from decimal import Decimal
from pathlib import Path

import pdfplumber

from leilao.entrada import DEFAULT_GROUPS
from leilao.models import Arrematante, Lot, ReportData
from leilao.recibo import (
    LARGURA_TEXTO,
    MARGEM,
    ReciboError,
    descricao_do_bem,
    exportar_recibo,
    exportar_recibos_por_arrematante,
    exportar_recibos_prontos,
    gerar_recibo,
    gerar_recibo_arrematante,
    pendencias_recibo,
    pendencias_recibo_arrematante,
)


def _arrematante():
    return Arrematante(
        id=-1,
        nome="MARIA DA SILVA",
        documento="123.456.789-00",
        endereco="Rua das Flores, 123, Centro, José Boiteux - SC",
        contato="(47) 99999-9999 / maria@example.com",
    )


def _lote(numero="01", valor_informado=True, arrematante_id=-1):
    return Lot(
        numero=numero,
        valor=Decimal("100.00"),
        grupo="Prefeitura",
        secao="Mobiliário em Geral",
        descricao_pl=(
            "01 Mobiliários em geral, contendo mesas, cadeiras, armários "
            "e carteiras escolares"
        ),
        valor_informado=valor_informado,
        arrematante_id=arrematante_id,
    )


def _data():
    return ReportData(
        grupos=[copy.deepcopy(DEFAULT_GROUPS["Prefeitura"])],
        lotes=[_lote()],
        arrematantes=[_arrematante()],
        venda_realizada=True,
    )


def _texto_pdf(caminho: Path) -> str:
    with pdfplumber.open(caminho) as pdf:
        return "\n".join(page.extract_text() or "" for page in pdf.pages)


class ReciboTests(unittest.TestCase):
    def test_gera_pdf_com_os_dados_do_recibo(self):
        data = _data()
        with tempfile.TemporaryDirectory() as temp:
            caminho = Path(temp) / "recibo.pdf"
            gerar_recibo(data, "01", caminho)
            self.assertTrue(caminho.exists())
            texto = _texto_pdf(caminho)
            for esperado in (
                "Recibo de Entrega",
                "bem arrematado",
                "Data: ____/____/____",
                "Nome/Empresa: MARIA DA SILVA",
                "CPF/CNPJ: 123.456.789-00",
                "Endereço: Rua das Flores",
                "Telefone/Email: (47) 99999-9999",
                "Lote nº: 01",
                "Descrição do Bem:",
                "Mobiliários em geral",
                "MARIA DA SILVA",
            ):
                self.assertIn(esperado, texto)

    def test_data_fica_em_branco_para_preenchimento_manual(self):
        data = _data()
        with tempfile.TemporaryDirectory() as temp:
            caminho = Path(temp) / "recibo.pdf"
            gerar_recibo(data, "01", caminho)
            texto = _texto_pdf(caminho)
            self.assertIn("Data: ____/____/____", texto)
            self.assertNotIn(date.today().strftime("%d/%m/%Y"), texto)

    def test_exige_dados_do_arrematante(self):
        data = _data()
        data.arrematantes = []
        mensagem = " ".join(pendencias_recibo(data, data.lotes[0]))
        self.assertIn("arrematante não cadastrado", mensagem)
        with tempfile.TemporaryDirectory() as temp:
            with self.assertRaises(ReciboError) as ctx:
                gerar_recibo(data, "01", Path(temp) / "recibo.pdf")
            self.assertIn("arrematante não cadastrado", str(ctx.exception))

    def test_exige_todos_os_campos_do_arrematante(self):
        data = _data()
        data.arrematantes[0].documento = ""
        mensagem = " ".join(pendencias_recibo(data, data.lotes[0]))
        self.assertIn("CPF/CNPJ não preenchido", mensagem)

    def test_exige_venda_realizada_e_lote_vendido(self):
        data = _data()
        data.venda_realizada = False
        self.assertIn(
            "venda do leilão ainda não registrada",
            " ".join(pendencias_recibo(data, data.lotes[0])),
        )
        data = _data()
        data.lotes[0].valor_informado = False
        self.assertIn(
            "lote sem valor de venda registrado",
            " ".join(pendencias_recibo(data, data.lotes[0])),
        )

    def test_um_recibo_por_lote_mesmo_com_o_mesmo_arrematante(self):
        data = _data()
        data.lotes.append(_lote(numero="02"))
        with tempfile.TemporaryDirectory() as temp:
            caminhos, pendentes = exportar_recibos_prontos(data, temp)
            self.assertEqual(pendentes, [])
            self.assertEqual(len(caminhos), 2)
            textos = [_texto_pdf(caminho) for caminho in caminhos]
            self.assertIn("Lote nº: 01", textos[0])
            self.assertIn("Lote nº: 02", textos[1])
            for texto in textos:
                self.assertIn("MARIA DA SILVA", texto)

    def test_recibo_por_arrematante_agrupa_os_lotes(self):
        data = _data()
        data.lotes.append(_lote(numero="02"))
        data.lotes.append(_lote(numero="03", arrematante_id=None))
        with tempfile.TemporaryDirectory() as temp:
            caminhos, pendentes = exportar_recibos_por_arrematante(
                data, temp
            )
            self.assertEqual(pendentes, [])
            self.assertEqual(len(caminhos), 1)
            self.assertIn("recibo_arrematante_maria-da-silva_", caminhos[0].name)
            texto = _texto_pdf(caminhos[0])
            self.assertIn("bens arrematados", texto)
            self.assertIn("Dados dos Bens Leiloados:", texto)
            self.assertIn("Lote nº: 01", texto)
            self.assertIn("Lote nº: 02", texto)
            self.assertNotIn("Lote nº: 03", texto)
            self.assertEqual(texto.count("MARIA DA SILVA"), 2)

    def test_um_recibo_por_arrematante(self):
        data = _data()
        data.arrematantes.append(
            Arrematante(
                id=-2,
                nome="JOAO SOUZA",
                documento="987.654.321-00",
                endereco="Rua Central, 45",
                contato="(47) 98888-7777",
            )
        )
        data.lotes.append(_lote(numero="02", arrematante_id=-2))
        with tempfile.TemporaryDirectory() as temp:
            caminhos, pendentes = exportar_recibos_por_arrematante(
                data, temp
            )
            self.assertEqual(pendentes, [])
            self.assertEqual(len(caminhos), 2)
            textos = [_texto_pdf(caminho) for caminho in caminhos]
            por_nome = {
                "MARIA DA SILVA": next(
                    texto for texto in textos if "MARIA DA SILVA" in texto
                ),
                "JOAO SOUZA": next(
                    texto for texto in textos if "JOAO SOUZA" in texto
                ),
            }
            self.assertIn("Lote nº: 01", por_nome["MARIA DA SILVA"])
            self.assertNotIn("Lote nº: 02", por_nome["MARIA DA SILVA"])
            self.assertIn("Lote nº: 02", por_nome["JOAO SOUZA"])
            self.assertNotIn("Lote nº: 01", por_nome["JOAO SOUZA"])

    def test_recibo_por_arrematante_ignora_arrematante_com_pendencia(self):
        data = _data()
        data.lotes[0].valor_informado = False
        pendencias = pendencias_recibo_arrematante(
            data, data.arrematantes[0]
        )
        self.assertIn(
            "lote 01 sem valor de venda registrado", " ".join(pendencias)
        )
        with tempfile.TemporaryDirectory() as temp:
            caminhos, pendentes = exportar_recibos_por_arrematante(
                data, temp
            )
            self.assertEqual(caminhos, [])
            self.assertEqual(len(pendentes), 1)
            self.assertEqual(pendentes[0][0].nome, "MARIA DA SILVA")

    def test_recibo_por_arrematante_pagina_lotes_demais(self):
        data = _data()
        for numero in range(2, 21):
            data.lotes.append(_lote(numero=f"{numero:02d}"))
        with tempfile.TemporaryDirectory() as temp:
            caminho = Path(temp) / "recibo.pdf"
            gerar_recibo_arrematante(data, -1, caminho)
            with pdfplumber.open(caminho) as pdf:
                self.assertGreaterEqual(len(pdf.pages), 2)
            texto = _texto_pdf(caminho)
            self.assertIn("Recibo de Entrega (continuação)", texto)
            for numero in range(1, 21):
                self.assertIn(f"Lote nº: {numero:02d}", texto)

    def test_descricao_do_bem_justificada(self):
        data = _data()
        data.lotes[0].descricao_pl = "01 " + (
            "Mobiliário escolar em geral, contendo mesas e cadeiras. " * 10
        )
        with tempfile.TemporaryDirectory() as temp:
            caminho = Path(temp) / "recibo.pdf"
            gerar_recibo(data, "01", caminho)
            with pdfplumber.open(caminho) as pdf:
                linhas = pdf.pages[0].extract_text_lines()
        linha = next(
            linha
            for linha in linhas
            if linha["text"].startswith("Descrição do Bem:")
        )
        self.assertAlmostEqual(linha["x0"], MARGEM, delta=1)
        self.assertAlmostEqual(
            linha["x1"], MARGEM + LARGURA_TEXTO, delta=2
        )

    def test_exportar_recibo_nao_sobrescreve(self):
        data = _data()
        with tempfile.TemporaryDirectory() as temp:
            primeiro = exportar_recibo(data, "01", temp)
            segundo = exportar_recibo(data, "01", temp)
            self.assertNotEqual(primeiro, segundo)
            self.assertTrue(primeiro.exists())
            self.assertTrue(segundo.exists())

    def test_descricao_remove_numero_do_lote(self):
        lote = _lote()
        self.assertTrue(descricao_do_bem(lote).startswith("Mobiliários"))


if __name__ == "__main__":
    unittest.main()
