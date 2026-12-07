"""Generate the delivery receipt PDF for an auction lot."""

from __future__ import annotations

import re
import sys
from datetime import datetime
from pathlib import Path

from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase.pdfmetrics import stringWidth
from reportlab.pdfgen import canvas

from .entrada import normalize_lot
from .models import Arrematante, Lot, ReportData, arrematante_do_lote, norm

PAGE_W, PAGE_H = A4

MARGEM = 85.0
LARGURA_TEXTO = 425.0
ALTURA_CABECALHO = 117.05
ALTURA_RODAPE = 98.2
TAMANHO_TITULO = 20.0
TAMANHO_TEXTO = 12.0
ENTRELINHA = 14.6

ROTULOS_ARREMATANTE = (
    ("nome", "Nome/Empresa"),
    ("documento", "CPF/CNPJ"),
    ("endereco", "Endereço"),
    ("contato", "Telefone/Email"),
)


class ReciboError(ValueError):
    """Erro de emissão do recibo com mensagem para o usuário."""


def _pasta_assets() -> Path:
    base = Path(
        getattr(sys, "_MEIPASS", Path(__file__).resolve().parents[1])
    )
    return base / "assets" / "recibo"


def descricao_do_bem(lote: Lot) -> str:
    """Return the lot description used on the receipt."""
    texto = (lote.descricao_pl or lote.secao or "").strip()
    texto = re.sub(r"^\d+\s+", "", texto).strip()
    return texto


def pendencias_recibo(data: ReportData, lote: Lot) -> list[str]:
    """List everything that must be filled before the receipt can be issued."""
    pendencias: list[str] = []
    if not data.venda_realizada:
        pendencias.append("venda do leilão ainda não registrada")
    if not lote.valor_informado:
        pendencias.append("lote sem valor de venda registrado")
    arrematante = arrematante_do_lote(data, lote)
    if arrematante is None:
        pendencias.append("arrematante não cadastrado")
    else:
        for atributo, rotulo in ROTULOS_ARREMATANTE:
            if not getattr(arrematante, atributo).strip():
                pendencias.append(f"{rotulo} não preenchido")
    if not descricao_do_bem(lote):
        pendencias.append("descrição do bem não preenchida")
    return pendencias


def _encontrar_lote(data: ReportData, numero: str) -> Lot:
    alvo = normalize_lot(numero)
    for lote in data.lotes:
        if normalize_lot(lote.numero) == alvo:
            return lote
    raise ReciboError(f"Lote {numero} não encontrado.")


def _wrap(texto: str, fonte: str, tamanho: float, largura: float) -> list[str]:
    palavras = " ".join(texto.split()).split()
    if not palavras:
        return [""]
    linhas: list[str] = []
    atual = ""
    for palavra in palavras:
        tentativa = f"{atual} {palavra}".strip()
        if stringWidth(tentativa, fonte, tamanho) <= largura:
            atual = tentativa
            continue
        if atual:
            linhas.append(atual)
            atual = ""
        if stringWidth(palavra, fonte, tamanho) <= largura:
            atual = palavra
            continue
        parte = ""
        for letra in palavra:
            tentativa_letra = parte + letra
            if stringWidth(tentativa_letra, fonte, tamanho) > largura:
                linhas.append(parte)
                parte = letra
            else:
                parte = tentativa_letra
        atual = parte
    if atual:
        linhas.append(atual)
    return linhas


def _baseline(top: float, tamanho: float) -> float:
    return PAGE_H - top - tamanho * 0.8


def _draw_justificado(
    c: canvas.Canvas,
    linha: str,
    x: float,
    y: float,
    fonte: str,
    tamanho: float,
    largura: float,
) -> None:
    palavras = linha.split()
    if len(palavras) < 2:
        c.drawString(x, y, linha)
        return
    extra = (largura - stringWidth(linha, fonte, tamanho)) / (
        len(palavras) - 1
    )
    if extra <= 0:
        c.drawString(x, y, linha)
        return
    texto = c.beginText(x, y)
    texto.setFont(fonte, tamanho)
    texto.setWordSpace(extra)
    texto.textOut(" ".join(palavras))
    c.drawText(texto)


def _draw_paragrafo(
    c: canvas.Canvas,
    texto: str,
    top: float,
    *,
    x: float = MARGEM,
    largura: float = LARGURA_TEXTO,
    fonte: str = "Helvetica",
    tamanho: float = TAMANHO_TEXTO,
    entrelinha: float = ENTRELINHA,
    justificado: bool = False,
) -> float:
    linhas = _wrap(texto, fonte, tamanho, largura)
    for indice, linha in enumerate(linhas):
        c.setFont(fonte, tamanho)
        y = _baseline(top, tamanho)
        if justificado and indice < len(linhas) - 1:
            _draw_justificado(c, linha, x, y, fonte, tamanho, largura)
        else:
            c.drawString(x, y, linha)
        top += entrelinha
    return top


def _draw_cabecalho_rodape(c: canvas.Canvas) -> None:
    assets = _pasta_assets()
    c.drawImage(
        ImageReader(str(assets / "cabecalho.png")),
        0,
        PAGE_H - ALTURA_CABECALHO,
        width=PAGE_W,
        height=ALTURA_CABECALHO,
        mask="auto",
    )
    c.drawImage(
        ImageReader(str(assets / "marca_dagua.png")),
        MARGEM,
        PAGE_H - (224.45 + 425.15),
        width=425.15,
        height=425.15,
        mask="auto",
    )
    c.drawImage(
        ImageReader(str(assets / "rodape.png")),
        -2.8,
        0,
        width=598.48,
        height=ALTURA_RODAPE,
        mask="auto",
    )


def _desenhar_recibo(
    lote: Lot,
    arrematante: Arrematante,
    caminho: Path,
) -> None:
    c = canvas.Canvas(str(caminho), pagesize=A4)
    c.setTitle(f"Recibo de Entrega - Lote {lote.numero}")
    c.setSubject("Recibo de entrega de bem arrematado em leilão")
    _draw_cabecalho_rodape(c)

    c.setFont("Helvetica-Bold", TAMANHO_TITULO)
    c.drawCentredString(
        PAGE_W / 2,
        _baseline(159.9, TAMANHO_TITULO),
        "Recibo de Entrega",
    )

    top = 196.5
    top = _draw_paragrafo(
        c,
        "Este recibo tem por finalidade registrar a entrega do bem arrematado "
        "em leilão, confirmando que o comprador recebeu o item conforme as "
        "condições estabelecidas no edital e no momento da arrematação.",
        top,
    )
    top += 6.1

    top = _draw_paragrafo(c, "Data: ____/____/____", top)
    top += 6.0

    top = _draw_paragrafo(
        c, "Dados do Arrematante:", top, fonte="Helvetica-Bold"
    )
    top += 6.1

    for atributo, rotulo in ROTULOS_ARREMATANTE:
        valor = getattr(arrematante, atributo).strip()
        top = _draw_paragrafo(c, f"{rotulo}: {valor}", top)
        top += 6.0

    top += 8.7
    top = _draw_paragrafo(
        c, "Dados do Bem Leiloado:", top, fonte="Helvetica-Bold"
    )
    top += 0.0
    top = _draw_paragrafo(c, f"Lote nº: {lote.numero}", top)
    top += 6.1

    descricao = descricao_do_bem(lote)
    _draw_paragrafo(
        c,
        f"Descrição do Bem: {descricao}",
        top,
        justificado=True,
    )

    c.setLineWidth(0.75)
    c.line(112.3, PAGE_H - 668.5, 482.6, PAGE_H - 668.5)
    nome = arrematante.nome.strip()
    tamanho = TAMANHO_TEXTO
    while (
        tamanho > 8
        and stringWidth(nome, "Helvetica", tamanho) > 370
    ):
        tamanho -= 0.5
    c.setFont("Helvetica", tamanho)
    c.drawCentredString(
        PAGE_W / 2, _baseline(678.0, tamanho), nome
    )

    c.showPage()
    c.save()


def _nome_arquivo(lote: Lot) -> str:
    numero = norm(lote.numero).lower()
    numero = re.sub(r"[^a-z0-9._-]+", "-", numero).strip("-._") or "lote"
    agora = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return f"recibo_lote_{numero}_{agora}.pdf"


def gerar_recibo(
    data: ReportData,
    lote_numero: str,
    caminho: str | Path,
) -> Path:
    """Write one receipt PDF for the given lot."""
    lote = _encontrar_lote(data, lote_numero)
    pendencias = pendencias_recibo(data, lote)
    if pendencias:
        raise ReciboError(
            f"Não é possível emitir o recibo do lote {lote.numero}: "
            + "; ".join(pendencias)
            + "."
        )
    arrematante = arrematante_do_lote(data, lote)
    assert arrematante is not None
    caminho = Path(caminho).expanduser()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    _desenhar_recibo(lote, arrematante, caminho)
    return caminho


def exportar_recibo(
    data: ReportData,
    lote_numero: str,
    pasta: str | Path,
) -> Path:
    """Generate a receipt PDF with an automatic file name."""
    lote = _encontrar_lote(data, lote_numero)
    pasta = Path(pasta).expanduser()
    pasta.mkdir(parents=True, exist_ok=True)
    nome = _nome_arquivo(lote)
    caminho = pasta / nome
    contador = 2
    while caminho.exists():
        caminho = pasta / f"{Path(nome).stem}_{contador}.pdf"
        contador += 1
    return gerar_recibo(data, lote.numero, caminho)


def exportar_recibos_prontos(
    data: ReportData,
    pasta: str | Path,
) -> tuple[list[Path], list[tuple[Lot, list[str]]]]:
    """Export one PDF per ready lot and report the ones still pending."""
    gerados: list[Path] = []
    pendentes: list[tuple[Lot, list[str]]] = []
    for lote in sorted(data.lotes, key=lambda l: l.numero_int):
        pendencias = pendencias_recibo(data, lote)
        if pendencias:
            pendentes.append((lote, pendencias))
            continue
        gerados.append(exportar_recibo(data, lote.numero, pasta))
    return gerados, pendentes
