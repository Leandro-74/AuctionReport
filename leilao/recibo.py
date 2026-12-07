"""Generate the delivery receipt PDFs for auction lots."""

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
LIMITE_CONTEUDO = 630.0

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


def _lotes_do_arrematante(
    data: ReportData, arrematante: Arrematante
) -> list[Lot]:
    if arrematante.id is None:
        return []
    return sorted(
        (
            lote
            for lote in data.lotes
            if lote.arrematante_id == arrematante.id
        ),
        key=lambda lote: lote.numero_int,
    )


def pendencias_recibo_arrematante(
    data: ReportData, arrematante: Arrematante
) -> list[str]:
    """List what must be filled before issuing one receipt for the buyer."""
    pendencias: list[str] = []
    if not data.venda_realizada:
        pendencias.append("venda do leilão ainda não registrada")
    for atributo, rotulo in ROTULOS_ARREMATANTE:
        if not getattr(arrematante, atributo).strip():
            pendencias.append(f"{rotulo} não preenchido")
    lotes = _lotes_do_arrematante(data, arrematante)
    if not lotes:
        pendencias.append("arrematante sem lotes vinculados")
    for lote in lotes:
        if not lote.valor_informado:
            pendencias.append(
                f"lote {lote.numero} sem valor de venda registrado"
            )
        if not descricao_do_bem(lote):
            pendencias.append(
                f"lote {lote.numero} com descrição do bem não preenchida"
            )
    return pendencias


def _encontrar_lote(data: ReportData, numero: str) -> Lot:
    alvo = normalize_lot(numero)
    for lote in data.lotes:
        if normalize_lot(lote.numero) == alvo:
            return lote
    raise ReciboError(f"Lote {numero} não encontrado.")


def _encontrar_arrematante(
    data: ReportData, arrematante_id: int
) -> Arrematante:
    for arrematante in data.arrematantes:
        if arrematante.id == arrematante_id:
            return arrematante
    raise ReciboError(f"Arrematante {arrematante_id} não encontrado.")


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


def _iniciar_pagina(
    c: canvas.Canvas,
    *,
    continuacao: bool = False,
    arrematante: Arrematante | None = None,
) -> float:
    _draw_cabecalho_rodape(c)
    titulo = (
        "Recibo de Entrega (continuação)"
        if continuacao
        else "Recibo de Entrega"
    )
    c.setFont("Helvetica-Bold", TAMANHO_TITULO)
    c.drawCentredString(
        PAGE_W / 2,
        _baseline(159.9, TAMANHO_TITULO),
        titulo,
    )
    top = 196.5
    if continuacao and arrematante is not None:
        top = _draw_paragrafo(
            c,
            f"Arrematante: {arrematante.nome}",
            top,
            fonte="Helvetica-Bold",
        )
        top += 6.0
    return top


def _nova_pagina(
    c: canvas.Canvas,
    arrematante: Arrematante,
    titulo_secao: str,
) -> float:
    c.showPage()
    top = _iniciar_pagina(
        c, continuacao=True, arrematante=arrematante
    )
    top = _draw_paragrafo(
        c, titulo_secao, top, fonte="Helvetica-Bold"
    )
    top += 6.1
    return top


def _desenhar_recibos(
    lotes: list[Lot],
    arrematante: Arrematante,
    caminho: Path,
) -> None:
    c = canvas.Canvas(str(caminho), pagesize=A4)
    if len(lotes) == 1:
        c.setTitle(f"Recibo de Entrega - Lote {lotes[0].numero}")
    else:
        c.setTitle(f"Recibo de Entrega - {arrematante.nome}")
    c.setSubject("Recibo de entrega de bem arrematado em leilão")

    top = _iniciar_pagina(c)
    if len(lotes) == 1:
        introducao = (
            "Este recibo tem por finalidade registrar a entrega do bem "
            "arrematado em leilão, confirmando que o comprador recebeu o "
            "item conforme as condições estabelecidas no edital e no "
            "momento da arrematação."
        )
    else:
        introducao = (
            "Este recibo tem por finalidade registrar a entrega dos bens "
            "arrematados em leilão, confirmando que o comprador recebeu os "
            "itens conforme as condições estabelecidas no edital e no "
            "momento da arrematação."
        )
    top = _draw_paragrafo(c, introducao, top)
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
    singular = len(lotes) == 1
    top = _draw_paragrafo(
        c,
        "Dados do Bem Leiloado:" if singular else "Dados dos Bens Leiloados:",
        top,
        fonte="Helvetica-Bold",
    )
    top += 6.1

    titulo_continuacao = (
        "Dados do Bem Leiloado (continuação):"
        if singular
        else "Dados dos Bens Leiloados (continuação):"
    )
    for indice, lote in enumerate(lotes):
        descricao = f"Descrição do Bem: {descricao_do_bem(lote)}"
        linhas = _wrap(
            descricao, "Helvetica", TAMANHO_TEXTO, LARGURA_TEXTO
        )
        altura = ENTRELINHA * (1 + len(linhas)) + 8.0
        if indice > 0 and top + altura > LIMITE_CONTEUDO:
            top = _nova_pagina(c, arrematante, titulo_continuacao)
        top = _draw_paragrafo(c, f"Lote nº: {lote.numero}", top)
        top += 6.1
        top = _draw_paragrafo(c, descricao, top, justificado=True)
        if indice < len(lotes) - 1:
            top += 8.0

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


def _nome_arquivo_arrematante(arrematante: Arrematante) -> str:
    ident = norm(arrematante.nome).lower()
    ident = re.sub(r"[^a-z0-9._-]+", "-", ident).strip("-._")
    ident = ident[:40].strip("-._") or "arrematante"
    agora = datetime.now().strftime("%Y-%m-%d_%H%M%S")
    return f"recibo_arrematante_{ident}_{agora}.pdf"


def _caminho_livre(pasta: Path, nome: str) -> Path:
    caminho = pasta / nome
    contador = 2
    while caminho.exists():
        caminho = pasta / f"{Path(nome).stem}_{contador}.pdf"
        contador += 1
    return caminho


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
    _desenhar_recibos([lote], arrematante, caminho)
    return caminho


def gerar_recibo_arrematante(
    data: ReportData,
    arrematante_id: int,
    caminho: str | Path,
) -> Path:
    """Write one receipt PDF grouping all lots of the given buyer."""
    arrematante = _encontrar_arrematante(data, arrematante_id)
    pendencias = pendencias_recibo_arrematante(data, arrematante)
    if pendencias:
        raise ReciboError(
            f"Não é possível emitir o recibo do arrematante "
            f"'{arrematante.nome}': " + "; ".join(pendencias) + "."
        )
    lotes = _lotes_do_arrematante(data, arrematante)
    caminho = Path(caminho).expanduser()
    caminho.parent.mkdir(parents=True, exist_ok=True)
    _desenhar_recibos(lotes, arrematante, caminho)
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
    caminho = _caminho_livre(pasta, _nome_arquivo(lote))
    return gerar_recibo(data, lote.numero, caminho)


def exportar_recibo_arrematante(
    data: ReportData,
    arrematante_id: int,
    pasta: str | Path,
) -> Path:
    """Generate a buyer receipt PDF with an automatic file name."""
    arrematante = _encontrar_arrematante(data, arrematante_id)
    pasta = Path(pasta).expanduser()
    pasta.mkdir(parents=True, exist_ok=True)
    caminho = _caminho_livre(
        pasta, _nome_arquivo_arrematante(arrematante)
    )
    return gerar_recibo_arrematante(data, arrematante_id, caminho)


def exportar_recibos_por_arrematante(
    data: ReportData,
    pasta: str | Path,
) -> tuple[list[Path], list[tuple[Arrematante, list[str]]]]:
    """Export one PDF per ready buyer and report the pending ones."""
    gerados: list[Path] = []
    pendentes: list[tuple[Arrematante, list[str]]] = []
    for arrematante in sorted(
        data.arrematantes, key=lambda a: norm(a.nome)
    ):
        if not _lotes_do_arrematante(data, arrematante):
            continue
        pendencias = pendencias_recibo_arrematante(data, arrematante)
        if pendencias:
            pendentes.append((arrematante, pendencias))
            continue
        if arrematante.id is None:
            continue
        gerados.append(
            exportar_recibo_arrematante(data, arrematante.id, pasta)
        )
    return gerados, pendentes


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
