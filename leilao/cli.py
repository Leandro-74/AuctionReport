"""Linha de comando do AuctionReport. Sem argumentos, abre a TUI."""

from __future__ import annotations

import argparse
import sys
from decimal import Decimal
from pathlib import Path

from .atualizacao import planejar_atualizacao
from .banco import (
    BANCO_NOME,
    PASTA_EXPORTACOES,
    caminho_banco,
    carregar_leilao,
    copiar_documentos,
    criar_leilao,
    migrar_planilha,
    salvar_leilao,
)
from .edicao import (
    EdicaoError,
    adicionar_arrematante,
    atribuir_arrematante,
    editar_arrematante,
    encontrar_lote,
)
from .entrada import importar_pdfs, ler_entrada, modelo_entrada, write_entrada
from .exportacao import exportar
from .models import Issue, ReportData, norm
from .money import format_brl
from .recibo import (
    ReciboError,
    exportar_recibo,
    exportar_recibos_por_arrematante,
    exportar_recibos_prontos,
)
from .relatorio import gerar_relatorio


def _utf8() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def _print_issues(issues: list[Issue]) -> None:
    erros = [i for i in issues if i.nivel == "erro"]
    avisos = [i for i in issues if i.nivel == "aviso"]
    if erros:
        print("\nERROS:")
        for issue in erros:
            print(f"  - {issue}")
    if avisos:
        print("\nAVISOS:")
        for issue in avisos:
            print(f"  - {issue}")


def _print_resumo(data: ReportData) -> None:
    print(
        f"\n{'Lote':<6} {'Grupo':<14} {'Bens':>5}  {'Valor do lote':>16}  "
        f"{'Soma dos bens':>16}  Situação"
    )
    print("-" * 80)
    total = Decimal("0.00")
    for resultado in sorted(data.resultados, key=lambda r: r.lote.numero_int):
        total += resultado.lote.valor
        situacao = "OK" if resultado.fecha else "ERRO"
        print(
            f"{resultado.lote.numero:<6} {resultado.lote.grupo:<14} "
            f"{len(resultado.bens):>5}  {format_brl(resultado.lote.valor):>16}  "
            f"{format_brl(resultado.soma):>16}  {situacao}"
        )
    print("-" * 80)
    print(
        f"{'TOTAL':<6} {'':<14} {sum(len(r.bens) for r in data.resultados):>5}  "
        f"{format_brl(total):>16}  {format_brl(total):>16}"
    )
    print("\nTotais por grupo:")
    for grupo in sorted(data.grupos, key=lambda g: (g.ordem, g.nome)):
        resultados = [
            r for r in data.resultados if norm(r.lote.grupo) == norm(grupo.nome)
        ]
        if not resultados:
            continue
        subtotal = sum((r.lote.valor for r in resultados), Decimal("0.00"))
        print(
            f"  {grupo.nome:<14} {len(resultados):>3} lote(s)  {format_brl(subtotal):>16}"
        )


def _cmd_importar(args: argparse.Namespace) -> int:
    relatorios: list[tuple[str, str]] = []
    for label, caminho in (
        ("Prefeitura", args.prefeitura),
        ("Saúde", args.saude),
    ):
        if caminho:
            if not Path(caminho).exists():
                print(f"ERRO: arquivo não encontrado: {caminho}")
                return 1
            relatorios.append((label, caminho))
    if not relatorios:
        print("ERRO: informe pelo menos --prefeitura ou --saude.")
        return 1
    if args.pl and not Path(args.pl).exists():
        print(f"ERRO: arquivo não encontrado: {args.pl}")
        return 1

    try:
        grupos, lotes, bens, issues = importar_pdfs(relatorios, args.pl)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1

    saida = Path(args.saida)
    write_entrada(saida, grupos, lotes, bens, issues)
    _print_issues(issues)
    print(f"\nPlanilha de entrada criada: {saida.resolve()}")
    print(
        f"{len(bens)} bens, {len(lotes)} lotes e {len(grupos)} grupo(s).\n"
        "Abra a planilha, confira os lotes e preencha o valor da venda.\n"
        "Depois gere o relatório com: python -m leilao gerar"
    )
    return 0


def _cmd_novo(args: argparse.Namespace) -> int:
    relatorios: list[tuple[str, str]] = []
    for label, caminho in (
        ("Prefeitura", args.prefeitura),
        ("Saúde", args.saude),
    ):
        if caminho:
            if not Path(caminho).exists():
                print(f"ERRO: arquivo não encontrado: {caminho}")
                return 1
            relatorios.append((label, caminho))
    if not relatorios:
        print("ERRO: informe pelo menos --prefeitura ou --saude.")
        return 1
    if args.pl and not Path(args.pl).exists():
        print(f"ERRO: arquivo não encontrado: {args.pl}")
        return 1

    pasta = Path(args.pasta).expanduser()
    db_path = caminho_banco(pasta)
    if db_path.exists():
        print(f"ERRO: já existe um leilão em {pasta}.")
        return 1

    try:
        grupos, lotes, bens, issues = importar_pdfs(relatorios, args.pl)
        data = criar_leilao(
            pasta,
            ReportData(
                grupos=grupos,
                lotes=lotes,
                bens=bens,
                venda_realizada=False,
            ),
        )
    except (ValueError, OSError) as exc:
        print(f"ERRO: {exc}")
        return 1

    documentos = list(relatorios)
    if args.pl:
        documentos.append(("Projeto de Lei", args.pl))
    try:
        copiar_documentos(db_path, documentos)
    except (ValueError, OSError) as exc:
        print(f"AVISO: os PDFs não puderam ser copiados: {exc}")

    _print_issues(issues)
    _print_issues(data.issues)
    _print_resumo(data)
    print(f"\nLeilão criado em: {pasta.resolve()}")
    print(f"Banco: {db_path.resolve()}")
    print(
        "A venda ainda não foi registrada. Use a TUI para informar os "
        "valores de venda."
    )
    return 0


def _cmd_atualizar(args: argparse.Namespace) -> int:
    db_path = Path(args.banco).expanduser()
    if db_path.is_dir():
        db_path = db_path / BANCO_NOME
    relatorios: list[tuple[str, str]] = []
    for label, caminho in (
        ("Prefeitura", args.prefeitura),
        ("Saúde", args.saude),
    ):
        if caminho:
            if not Path(caminho).exists():
                print(f"ERRO: arquivo não encontrado: {caminho}")
                return 1
            relatorios.append((label, caminho))
    if not relatorios:
        print("ERRO: informe pelo menos --prefeitura ou --saude.")
        return 1
    if args.pl and not Path(args.pl).exists():
        print(f"ERRO: arquivo não encontrado: {args.pl}")
        return 1

    try:
        data = carregar_leilao(db_path)
        plano = planejar_atualizacao(data, relatorios, args.pl)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1

    _print_issues(plano.avisos)
    print(
        f"\nNovos bens: {len(plano.novos)} | "
        f"Alterados: {len(plano.alterados)} | "
        f"Ausentes: {len(plano.ausentes)} | "
        f"Novos lotes: {len(plano.novos_lotes)} | "
        f"Novos grupos: {len(plano.novos_grupos)}"
    )
    for bem in plano.novos[:20]:
        print(f"  NOVO: {bem.codigo or '(sem código)'} ({bem.origem or '-'})")
    for alteracao in plano.alterados[:20]:
        campos = ", ".join(
            f"{campo}: {antigo!r} -> {novo!r}"
            for campo, (antigo, novo) in alteracao.campos.items()
        )
        print(
            f"  ALTERADO: {alteracao.bem.codigo or '(sem código)'} "
            f"({alteracao.bem.origem or '-'}): {campos}"
        )
    for bem in plano.ausentes[:20]:
        print(f"  AUSENTE: {bem.codigo or '(sem código)'} ({bem.origem or '-'})")
    for lote in plano.novos_lotes:
        print(f"  NOVO LOTE: {lote.numero} ({lote.grupo})")

    if not plano.tem_mudancas:
        print("\nNenhuma alteração para aplicar.")
        return 0
    if not args.aplicar:
        print("\nNada foi alterado. Use --aplicar para gravar a atualização.")
        return 0

    plano.aplicar(data)
    try:
        data = salvar_leilao(db_path, data)
    except (ValueError, OSError) as exc:
        print(f"ERRO: {exc}")
        return 1

    documentos = list(relatorios)
    if args.pl:
        documentos.append(("Projeto de Lei", args.pl))
    try:
        copiar_documentos(db_path, documentos)
    except (ValueError, OSError) as exc:
        print(f"AVISO: os PDFs não puderam ser copiados: {exc}")

    _print_issues(data.issues)
    _print_resumo(data)
    print(f"\nLeilão atualizado em: {db_path.resolve()}")
    return 0


def _cmd_migrar(args: argparse.Namespace) -> int:
    pasta = Path(args.pasta).expanduser()
    try:
        data = migrar_planilha(args.entrada, pasta)
    except (ValueError, OSError) as exc:
        print(f"ERRO: {exc}")
        return 1
    _print_issues(data.issues)
    _print_resumo(data)
    print(f"\nLeilão migrado para: {pasta.resolve()}")
    print(f"Banco: {caminho_banco(pasta).resolve()}")
    return 0


def _cmd_exportar(args: argparse.Namespace) -> int:
    db_path = Path(args.banco).expanduser()
    if db_path.is_dir():
        db_path = db_path / BANCO_NOME
    try:
        data = carregar_leilao(db_path)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1

    _print_issues(data.issues)
    if not data.venda_realizada:
        print(
            "\nA venda do leilão ainda não foi realizada. "
            "Registre os valores de venda pela TUI antes de exportar."
        )
        return 1
    if data.erros:
        print("\nCorrija os erros antes de exportar.")
        return 1

    pasta = (
        Path(args.saida).expanduser()
        if args.saida
        else db_path.parent / "exportacoes"
    )
    try:
        xlsx = exportar(
            data,
            pasta,
            nome_base=args.nome,
            incluir_resumo=args.com_resumo,
        )
    except (ValueError, OSError) as exc:
        print(f"ERRO: {exc}")
        return 1

    print(f"\nXLSX gerado: {xlsx.resolve()}")
    return 0


def _cmd_arrematante(args: argparse.Namespace) -> int:
    try:
        data = _ler_leilao(args.banco)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1
    if not data.venda_realizada:
        print(
            "ERRO: a venda do leilão ainda não foi realizada. "
            "Registre os valores de venda antes do cadastro."
        )
        return 1
    try:
        lote = encontrar_lote(data, args.lote)
    except EdicaoError as exc:
        print(f"ERRO: {exc}")
        return 1
    if not lote.valor_informado:
        print(
            f"ERRO: o lote {lote.numero} está sem valor de venda registrado."
        )
        return 1
    if not args.nome.strip():
        print("ERRO: informe o nome ou a empresa do arrematante.")
        return 1

    documento = args.documento.strip()
    existente = next(
        (
            arrematante
            for arrematante in data.arrematantes
            if documento and arrematante.documento.strip() == documento
        ),
        None,
    )
    try:
        if existente is not None:
            arrematante = editar_arrematante(
                data,
                existente.id or 0,
                nome=args.nome,
                documento=args.documento,
                endereco=args.endereco,
                contato=args.contato,
            )
        else:
            arrematante = adicionar_arrematante(
                data,
                nome=args.nome,
                documento=args.documento,
                endereco=args.endereco,
                contato=args.contato,
            )
        atribuir_arrematante(data, lote.numero, arrematante.id)
        banco = Path(args.banco).expanduser()
        if banco.is_dir():
            banco = banco / BANCO_NOME
        salvar_leilao(banco, data)
    except (EdicaoError, OSError, ValueError) as exc:
        print(f"ERRO: {exc}")
        return 1

    print(
        f"Arrematante '{arrematante.nome}' vinculado ao lote {lote.numero}."
    )
    return 0


def _cmd_recibo(args: argparse.Namespace) -> int:
    try:
        data = _ler_leilao(args.banco)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1
    if not data.venda_realizada:
        print(
            "ERRO: a venda do leilão ainda não foi realizada. "
            "Registre os valores de venda antes de emitir recibos."
        )
        return 1

    banco = Path(args.banco).expanduser()
    if banco.is_dir():
        banco = banco / BANCO_NOME
    pasta = (
        Path(args.saida).expanduser()
        if args.saida
        else banco.parent / PASTA_EXPORTACOES
    )
    try:
        if args.lote:
            caminho = exportar_recibo(data, args.lote, pasta)
            print(f"Recibo gerado: {caminho.resolve()}")
            return 0
        if args.por_arrematante:
            gerados, pendentes = exportar_recibos_por_arrematante(
                data, pasta
            )
        else:
            gerados, pendentes = exportar_recibos_prontos(data, pasta)
    except (ReciboError, OSError) as exc:
        print(f"ERRO: {exc}")
        return 1

    for caminho in gerados:
        print(f"Recibo gerado: {caminho.resolve()}")
    for item, pendencias in pendentes:
        referencia = (
            item.nome if args.por_arrematante else item.numero
        )
        print(
            f"PENDENTE: {'arrematante' if args.por_arrematante else 'lote'} "
            f"{referencia}: " + "; ".join(pendencias)
        )
    if not gerados:
        print("\nNenhum recibo foi gerado.")
        return 1
    print(f"\n{len(gerados)} recibo(s) gerado(s) em {pasta.resolve()}")
    return 0


def _cmd_gerar(args: argparse.Namespace) -> int:
    try:
        data = ler_entrada(args.entrada)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1

    _print_issues(data.issues)
    _print_resumo(data)
    if data.erros:
        print("\nO relatório não foi gerado. Corrija os erros acima.")
        return 1

    try:
        saida = gerar_relatorio(data, args.saida, incluir_resumo=args.com_resumo)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1
    print(f"\nRelatório gerado: {saida.resolve()}")
    return 0


def _ler_leilao(caminho: str | Path) -> ReportData:
    caminho = Path(caminho)
    if caminho.is_dir():
        caminho = caminho / BANCO_NOME
    if caminho.suffix.lower() == ".db":
        return carregar_leilao(caminho)
    return ler_entrada(caminho)


def _cmd_conferir(args: argparse.Namespace) -> int:
    try:
        data = _ler_leilao(args.entrada)
    except ValueError as exc:
        print(f"ERRO: {exc}")
        return 1
    _print_issues(data.issues)
    _print_resumo(data)
    if data.erros:
        print("\nExistem erros que impedem a geração do relatório.")
        return 1
    if not data.venda_realizada:
        print("\nVenda ainda não realizada. Nenhum valor de venda foi registrado.")
        return 0
    print("\nTudo certo: todos os lotes fecham exatamente.")
    return 0


def _cmd_modelo(args: argparse.Namespace) -> int:
    saida = modelo_entrada(args.saida)
    print(f"Modelo criado: {saida.resolve()}")
    return 0


def main(argv: list[str] | None = None) -> int:
    _utf8()
    parser = argparse.ArgumentParser(
        prog="python -m leilao",
        description="AuctionReport: relatórios de bens de leilão em Excel.",
    )
    sub = parser.add_subparsers(dest="comando")

    p_novo = sub.add_parser(
        "novo", help="lê os PDFs e cria a pasta e o banco do leilão"
    )
    p_novo.add_argument("--prefeitura", help="PDF do relatório da Prefeitura")
    p_novo.add_argument("--saude", help="PDF do relatório da Saúde")
    p_novo.add_argument("--pl", help="PDF do projeto de lei com os lotes")
    p_novo.add_argument(
        "--pasta", required=True, help="pasta do leilão a criar"
    )
    p_novo.set_defaults(func=_cmd_novo)

    p_at = sub.add_parser(
        "atualizar", help="compara PDFs novos com o banco do leilão"
    )
    p_at.add_argument("banco", nargs="?", default=BANCO_NOME)
    p_at.add_argument("--prefeitura", help="PDF novo da Prefeitura")
    p_at.add_argument("--saude", help="PDF novo da Saúde")
    p_at.add_argument("--pl", help="PDF do projeto de lei")
    p_at.add_argument(
        "--aplicar",
        action="store_true",
        help="grava as alterações (sem esta opção apenas mostra o resumo)",
    )
    p_at.set_defaults(func=_cmd_atualizar)

    p_mig = sub.add_parser(
        "migrar", help="converte uma planilha de entrada antiga em banco"
    )
    p_mig.add_argument("entrada", help="planilha .xlsx de entrada")
    p_mig.add_argument(
        "--pasta", required=True, help="pasta do leilão a criar"
    )
    p_mig.set_defaults(func=_cmd_migrar)

    p_exp = sub.add_parser(
        "exportar", help="gera o XLSX a partir do banco"
    )
    p_exp.add_argument("banco", nargs="?", default=BANCO_NOME)
    p_exp.add_argument("--saida", help="pasta de exportação")
    p_exp.add_argument("--nome", help="nome base do arquivo")
    p_exp.add_argument(
        "--com-resumo",
        action="store_true",
        help="incluir a aba extra de conferência (Resumo)",
    )
    p_exp.set_defaults(func=_cmd_exportar)

    p_rec = sub.add_parser(
        "recibo", help="gera recibos de entrega em PDF"
    )
    p_rec.add_argument("banco", nargs="?", default=BANCO_NOME)
    grupo_rec = p_rec.add_mutually_exclusive_group()
    grupo_rec.add_argument(
        "--lote",
        help="número do lote; gera um recibo independente para ele",
    )
    grupo_rec.add_argument(
        "--por-arrematante",
        action="store_true",
        help=(
            "gera um recibo por arrematante, agrupando todos os lotes "
            "do mesmo comprador"
        ),
    )
    p_rec.add_argument("--saida", help="pasta de saída dos PDFs")
    p_rec.set_defaults(func=_cmd_recibo)

    p_arr = sub.add_parser(
        "arrematante", help="cadastra o arrematante de um lote após a venda"
    )
    p_arr.add_argument("banco", nargs="?", default=BANCO_NOME)
    p_arr.add_argument("--lote", required=True, help="número do lote")
    p_arr.add_argument("--nome", required=True, help="nome ou empresa")
    p_arr.add_argument("--documento", default="", help="CPF/CNPJ")
    p_arr.add_argument("--endereco", default="", help="endereço")
    p_arr.add_argument("--contato", default="", help="telefone/email")
    p_arr.set_defaults(func=_cmd_arrematante)

    p_imp = sub.add_parser(
        "importar", help="(legado) lê os PDFs e cria a planilha de entrada"
    )
    p_imp.add_argument("--prefeitura", help="PDF do relatório da Prefeitura")
    p_imp.add_argument("--saude", help="PDF do relatório da Saúde")
    p_imp.add_argument("--pl", help="PDF do projeto de lei com os lotes")
    p_imp.add_argument(
        "-o", "--saida", default="leilao_entrada.xlsx", help="planilha de entrada a criar"
    )
    p_imp.set_defaults(func=_cmd_importar)

    p_ger = sub.add_parser("gerar", help="gera o relatório final")
    p_ger.add_argument("entrada", nargs="?", default="leilao_entrada.xlsx")
    p_ger.add_argument("-o", "--saida", default="relatorio_leilao.xlsx")
    p_ger.add_argument(
        "--com-resumo",
        action="store_true",
        help="incluir a aba extra de conferência (Resumo)",
    )
    p_ger.set_defaults(func=_cmd_gerar)

    p_con = sub.add_parser(
        "conferir", help="confere um banco (.db) ou uma planilha (.xlsx)"
    )
    p_con.add_argument("entrada", nargs="?", default=BANCO_NOME)
    p_con.set_defaults(func=_cmd_conferir)

    p_mod = sub.add_parser("modelo", help="cria uma planilha de entrada vazia")
    p_mod.add_argument("-o", "--saida", default="modelo_leilao.xlsx")
    p_mod.set_defaults(func=_cmd_modelo)

    args = parser.parse_args(argv)
    if not args.comando:
        from .tui import main_tui

        try:
            return main_tui()
        except KeyboardInterrupt:
            print("\nAté mais.")
            return 0
    try:
        return args.func(args)
    except KeyboardInterrupt:
        print("\nCancelado.")
        return 130
    except Exception as exc:
        print(f"ERRO inesperado: {exc}")
        return 1
